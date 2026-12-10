# Stripwatch, explained simply

**The medicine recall India never had.**

Team: Crack The Puzzle (TM-64B56385892), Hanniel Vinu.
Event: Campus to Cloud Hackathon sponsored by AWS, Techfest IIT Bombay. **Selected for the finals (top 35).** Demo Day: 17 December 2026, IIT Bombay. Format: 3-minute live demo, then 2 minutes of questions.

---

## 1. The idea in one sentence
> Take one photo of your parents' medicine box, and Stripwatch tells you what is expired, banned or has failed a government test. Then it keeps watching, and warns the family the day anything in that box is flagged.

---

## 2. The story, like explaining to a child

Every home has a medicine box: a drawer or a plastic box in the kitchen with strips of tablets and bottles of syrup.

Every month, India's medicine police (the regulator, called **CDSCO**) buy medicines from shops and test them in a lab. Some fail. Some tablets don't dissolve properly, so they don't work. Some are fake. A few are even poisonous. The regulator writes the failed ones in a **list** and puts it on its website.

**But nobody tells the families who already bought those medicines.**
- The list is a long government table that ordinary people never see.
- India has **no law** that forces shops to take these medicines back from homes (there is no "recall").
- So the failed strip just stays in the drawer, and grandpa keeps taking it.

**A real example:** in 2025, a cough syrup called **Coldrif** (batch **SR-13**) was found to contain a poisonous chemical and was linked to the deaths of children in Madhya Pradesh. When it was put on the list, it was still months away from its expiry date: it was still in homes.

**Stripwatch is like a smoke alarm for the medicine box.** You set it up once. Most days it stays quiet. The day the danger appears, it rings, and it rings for the right family.

---

## 3. Who it is for (one specific person, not "everyone")

**Ramesh, 68**, takes three tablets every morning: one for blood pressure, one for diabetes, one for acidity. He cannot read the tiny print on the strips.

**His daughter Priya, 34**, works in Pune and orders his medicines online. She worries about him but has no way to know if any of his tablets is on a government failed list.

Stripwatch is built for **Priya and Ramesh**: the son or daughter who manages an elderly parent's daily medicines, and the parent who should not have to do anything.

---

## 4. The problem in numbers (all measured on the government's own lists)

We collected **26 monthly government lists** (June 2024 to October 2026) and turned them into one clean database: **3,823 failed batches**.

| What we found | Number | What it means |
|---|---|---|
| Failed batches still **within their expiry date** when the list came out | **97.1%** | When a batch is caught, it is almost always still inside people's homes |
| Time left before expiry, typical case | **13 months** | For about a year, families keep using a medicine that has already failed |
| Time from making a batch to catching it, typical case | **9 months** | Checking at the shop is too early: on the day you buy, it's not on any list yet |
| Failed batches that are **everyday medicines** for BP, diabetes, heart, thyroid, acidity | **646** (about 1 in 6) | Exactly the tablets elders take every day |
| Of those, failed because the tablet **may not dissolve or may not have the right dose** | **65%** | The BP tablet may simply not be working |
| Failed batches **still in date right now** (Nov 2026) | **2,443** | Possibly in someone's home today |

(The everyday-medicine numbers come from matching medicine names, so they are approximate.)

---

## 5. What exists today, and why it fails

| What people can do today | Why it doesn't help |
|---|---|
| Nothing (most families don't know these lists exist) | Zero checks |
| Open 26 government PDFs and search by hand | Nobody does this, and it's out of date next month |
| A few websites let you type one batch number | You check once, at purchase, when the batch is almost never listed yet |
| Hear it on the news | Only for big disasters, and late |

**What is new in Stripwatch:** it keeps watching after you buy, which is exactly when batches get caught. We found no other tool that does this.

---

## 6. How it works (the flow)

```
 ① Priya takes ONE photo of her father's medicine box
          │
          ▼
 ② AI (Amazon Bedrock) reads every strip:
    name, batch number, expiry date
          │
          ▼
 ③ Simple, tested rules (not the AI) check each strip:
       • Expired or expiring soon?
       • A banned combination?
       • On a government failed list?
          │
          ▼
 ④ Results in big colours, read aloud in English, Hindi or Tamil
       🛡️ green: not on any list yet (not "safe")
       ⚠️ amber: possible match, ask your chemist
       ⛔ red:   on the failed list
          │
          ▼
 ⑤ Priya taps "Watch my medicines". The box is saved (no login, no name stored).
          │
          ▼
 ⑥ Every morning at 6:30, a robot on AWS reads the newest government list
          │
          ▼
 ⑦ If a saved strip appears on a new list:
    Priya gets an alert, the box page turns red,
    and it speaks: "Show this to your chemist before the next dose."
```

**Important safety rules built in:**
- It never says "safe". It says "not on any list yet, we keep watching".
- It never says "stop your medicine". It always says "show your chemist or doctor before the next dose and ask for a different batch".
- Every warning links to the government list it came from.
- The AI only **reads** the print. The decision is made by fixed, tested rules, so the same strip always gets the same answer.

---

## 7. The wow moments in the demo

**Moment 1: a question to the room (the hook).**
"Raise your hand if you buy medicines for your parents. Do you know if any of them failed a government test? Nobody does."

**Moment 2: one photo, everything read and spoken.**
I photograph three strips together. In a few seconds each one appears with its colour, and the phone **speaks** the result. (Being built before 17 Dec: the expired and banned checks shown on that same screen.)

**Moment 3: the surprise. The judge's own phone turns red.**
- A judge scans a QR code and opens the saved medicine box on **their own phone**.
- I press one button that replays a real government list (October 2026), exactly as the daily robot does.
- About 10 seconds later, the **judge's phone** vibrates, turns red, and speaks the warning in Hindi.
- Nothing is faked: the list is real, and the batch on it is real. The strip label I hold is a replica of that real batch, and I say so out loud.

**Moment 4 (planned): eyes closed.**
A judge closes their eyes. The phone guides them by voice and reads the medicine's name, expiry and status aloud: this is how a blind or elderly person would use it.

---

## 8. Before and after

| | Before | With Stripwatch |
|---|---|---|
| Checking a box of 6 strips | Practically impossible (26 government PDFs) | 10 seconds, one photo |
| How long the box is protected | Never | For the whole life of the medicine |
| Who finds out when a batch fails | Nobody | The parent (spoken in his language) and the child (alert) |
| Expired strips | Found by luck | Found in the first photo |

---

## 9. Who pays, and can it grow?

- **Families: always free.** Safety should not depend on income.
- **Chemists pay for "Shelf Check"** (being built): they scan their shelf to make sure they are not selling a failed batch. Selling one is an offence for a shop, so they have a reason to pay. (We will confirm the exact law section before quoting it.)
- **Later:** pharmacy chains, online pharmacies, health insurers, and state drug departments that need a way to reach families.
- **Running cost:** very small. One AI reading per photo, and almost nothing when idle. We will show the real AWS bill.
- **Scale:** the whole list fits in one small file, so checking is instant. One daily robot serves every user, so it works the same for 10 families or 10 lakh.

---

## 10. How it is built (for the technical judge)

| Part | AWS service | Why |
|---|---|---|
| Reads the strip photo | Amazon Bedrock (Nova) | AI that can read small printed text from a photo; pay per photo |
| Runs the app's logic | AWS Lambda + API Gateway | Runs only when used; costs nothing when idle |
| Daily 6:30 AM check of new lists | Amazon EventBridge Scheduler | A reliable alarm clock in the cloud |
| Stores the failed-batch list | Amazon S3 | One file, loaded into memory: instant checks |
| Stores saved medicine boxes | Amazon DynamoDB | Finds every family that owns a newly failed batch in one step |
| Speaks results | Amazon Polly | Indian English and Hindi voices |
| Sends alert emails | Amazon SES | Email to the family |
| Serves the website | Amazon CloudFront | Fast, secure, works on any phone browser, no app install |

Proof it works:
- 39 automated tests.
- The parser matches the government's own row counts at 99.8% on average.
- Code is public: github.com/hannielvinu/Stripwatch

---

## 11. Honest status: what is done and what is left

| Done | Being done before 17 Dec |
|---|---|
| Database of 3,823 real failed batches, with measured numbers | Put it live on AWS (deploy) |
| Photo reading, checking rules, saved boxes, daily robot | Expired and banned-combination checks on every photo |
| English, Hindi, Tamil; spoken results | Separate, calmer wording for "suspected fake" and label-only failures |
| The judge's-phone-turns-red demo (tested) | Talk mode for blind and elderly users; parent's-box view for the child |
| 39 tests, research-style README, idea brief, demo video | Visits to 3–5 chemists and 10 homes; photo accuracy on 30+ real strips |
| | Final deck (7 slides), backup video, rehearsals |

---

## 12. Hard questions judges may ask (short answers)

- **"This already exists."** Others check once, at the shop. We watch after purchase, which is when batches actually get caught.
- **"Why hasn't Google or the government built it?"** No company earns money by telling customers their medicine failed, the data is stuck in PDFs, and there is no recall law forcing anyone to.
- **"What if the AI reads it wrong?"** The user sees what was read and can correct it, and fixed rules decide, never the AI. Look-alike letters (O and 0) only ever give "check with your chemist".
- **"Fake medicines copy real batch numbers."** Then the alert says "fakes of this batch were found; confirm your pack came from a licensed chemist with a bill". It never says your pack is fake.
- **"Will people really use it?"** One photo, once. Expired medicines show up in the first photo, so it's useful from day one.
- **"Who benefits most?"** Elderly and blind people, who cannot read the tiny batch and expiry print at all. Stripwatch reads it aloud.
- **"Who pays?"** Chemists, through Shelf Check. Families are always free.

---

## 13. The pitch (7 slides)
1. **Question to the room:** "Who buys medicines for a parent? Do you know if any failed a test?"
2. **Evidence:** Coldrif SR-13; 26 government lists; no recall law.
3. **The cost:** 646 everyday-medicine batches failed; 65% may not work properly; 97.1% are still in homes when caught.
4. **Solution:** the one sentence + the home screen.
5. **Live demo:** one photo → spoken result → the judge's phone turns red.
6. **Before and after.**
7. **How it's built on AWS, who pays, and the team.**
