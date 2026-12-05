"""Alert texts (English, Hindi, Tamil), email via Amazon SES, voice via Amazon Polly.

Safety wording rules (fixed, reviewed):
  * say what the government list says, with its month and a link to the source;
  * never say "safe"; never tell anyone to stop a prescribed medicine on their own;
  * the action is always: show this to your chemist or doctor before the next dose, ask for another batch.
"""
from __future__ import annotations

import hashlib
import html
import os

KIND = {
    "en": {"nsq": "failed a quality test", "spurious": "suspected fake", "misbranded": "wrongly labelled", "adulterated": "adulterated (contaminated)"},
    "hi": {"nsq": "गुणवत्ता जाँच में फेल", "spurious": "नकली होने का संदेह", "misbranded": "गलत लेबल", "adulterated": "मिलावटी (दूषित)"},
    "ta": {"nsq": "தரச் சோதனையில் தோல்வி", "spurious": "போலி என்ற சந்தேகம்", "misbranded": "தவறான லேபிள்", "adulterated": "கலப்படம் (மாசு)"},
}

ALERT = {
    "en": ("Stripwatch alert: a medicine in your box is on the government's failed list",
           "{product}, batch {batch}, is on the list published by India's medicine regulator (CDSCO): {kind}, reported {month}. "
           "Do not stop a prescribed medicine on your own. Show this message to your chemist or doctor before the next dose and ask for a different batch."),
    "hi": ("स्ट्रिपवॉच चेतावनी: आपके घर की एक दवा सरकार की फेल सूची में है",
           "{product}, बैच {batch}, भारत के दवा नियामक (CDSCO) की सूची में है: {kind}, {month}। "
           "डॉक्टर की लिखी दवा अपने आप बंद न करें। अगली खुराक से पहले यह संदेश अपने केमिस्ट या डॉक्टर को दिखाएँ और दूसरा बैच माँगें।"),
    "ta": ("ஸ்ட்ரிப்வாட்ச் எச்சரிக்கை: உங்கள் வீட்டில் உள்ள ஒரு மருந்து அரசின் தோல்விப் பட்டியலில் உள்ளது",
           "{product}, பேட்ச் {batch}, இந்திய மருந்து ஒழுங்குமுறை அமைப்பின் (CDSCO) பட்டியலில் உள்ளது: {kind}, {month}. "
           "மருத்துவர் எழுதிய மருந்தை நீங்களாக நிறுத்த வேண்டாம். அடுத்த டோஸுக்கு முன் இந்தச் செய்தியை உங்கள் மருந்தாளர் அல்லது மருத்துவரிடம் காட்டி, வேறு பேட்சைக் கேளுங்கள்."),
}

POLLY_VOICE = {"en": ("en-IN", "Kajal"), "hi": ("hi-IN", "Kajal")}  # Polly has no Tamil voice: the app uses the phone's own voice


def month_text(ym: str | None, lang: str) -> str:
    if not ym:
        return ""
    y, m = ym.split("-")
    names = {"en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
             "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
             "ta": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split()}
    return f"{names.get(lang, names['en'])[int(m) - 1]} {y}"


def alert_text(record: dict, item: dict, lang: str = "en") -> tuple[str, str]:
    lang = lang if lang in ALERT else "en"
    subject, body = ALERT[lang]
    return subject, body.format(product=item.get("product") or record.get("product"), batch=item.get("batch") or record.get("batch"),
                                kind=KIND[lang].get(record.get("kind"), KIND[lang]["nsq"]), month=month_text(record.get("report_month"), lang))


def send_email(to: str, subject: str, text: str, link: str, source_url: str | None = None) -> str:
    import boto3

    sender = os.environ["ALERT_FROM"]
    src = f'<p style="color:#555;font-size:14px">Source: <a href="{html.escape(source_url)}">{html.escape(source_url)}</a></p>' if source_url else ""
    body_html = (f'<div style="font-family:Arial,sans-serif;font-size:18px;line-height:1.5;max-width:560px">'
                 f'<p>{html.escape(text)}</p><p><a href="{html.escape(link)}" style="background:#0b5cff;color:#fff;padding:12px 18px;'
                 f'border-radius:10px;text-decoration:none;display:inline-block">Open your medicine box</a></p>{src}'
                 f'<p style="color:#777;font-size:13px">Stripwatch checks the public lists of India\'s medicine regulator. '
                 f'Not on a list does not mean a medicine is safe. This is not medical advice.</p></div>')
    r = boto3.client("ses").send_email(Source=sender, Destination={"ToAddresses": [to]},
                                       Message={"Subject": {"Data": subject, "Charset": "UTF-8"},
                                                "Body": {"Text": {"Data": f"{text}\n\n{link}", "Charset": "UTF-8"},
                                                         "Html": {"Data": body_html, "Charset": "UTF-8"}}})
    return r["MessageId"]


def speak(text: str, lang: str, bucket: str | None = None) -> tuple[bytes | None, str | None]:
    """MP3 from Amazon Polly (cached in S3 by text hash). Returns (audio, s3_key) or (None, None) if no voice."""
    if lang not in POLLY_VOICE:
        return None, None
    import boto3

    code, voice = POLLY_VOICE[lang]
    key = "voice/" + hashlib.sha256(f"{lang}|{voice}|{text}".encode()).hexdigest() + ".mp3"
    s3 = boto3.client("s3") if bucket else None
    if s3:
        try:
            return s3.get_object(Bucket=bucket, Key=key)["Body"].read(), key
        except s3.exceptions.NoSuchKey:
            pass
    polly = boto3.client("polly")
    try:
        r = polly.synthesize_speech(Text=text, OutputFormat="mp3", VoiceId=voice, LanguageCode=code, Engine="neural")
    except Exception:  # noqa: BLE001  neural not offered in this region: use the standard engine
        r = polly.synthesize_speech(Text=text, OutputFormat="mp3", VoiceId="Aditi", LanguageCode=code, Engine="standard")
    audio = r["AudioStream"].read()
    if s3:
        s3.put_object(Bucket=bucket, Key=key, Body=audio, ContentType="audio/mpeg")
    return audio, key


def deliver(alert: dict, shelf: dict) -> str:
    """Send one alert: email if the family confirmed an address, otherwise it waits on their box page."""
    lang = shelf.get("lang", "en")
    subject, text = alert_text(alert["record"], alert["item"], lang)
    if shelf.get("email") and shelf.get("email_verified") and os.environ.get("ALERT_FROM"):
        site = os.environ.get("SITE_URL", "").rstrip("/")
        link = f"{site}/#/box/{alert['shelf']}.{shelf.get('link_key', '')}"
        try:
            send_email(shelf["email"], subject, text, link, alert["record"].get("source_url"))
            return "email"
        except Exception as e:  # noqa: BLE001
            print("email failed", repr(e))
    return "app"
