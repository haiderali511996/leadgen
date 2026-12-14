# Aliprogrammers LLC Lead-Generation Playbook

**Offer:** AI automations and custom software (Python, modern JS, PHP, LLMs), with SEO and digital marketing as an add-on.

**Who it targets (ICP):**

| Code | Profile | Decision-maker | Typical project |
|---|---|---|---|
| **A** | SMBs with 10–200 staff drowning in manual work (agencies, e-commerce, real estate, recruitment, clinics, law/accounting, logistics) | Founder, COO, head of operations | AI automation, $3k–$25k |
| **B** | Non-technical founders and small SaaS teams who need a product built | Founder | MVP build, $5k–$40k |
| **C** | Local businesses with a weak website or Google presence | Owner | Website + SEO, $500–$3k |

Files in this repo:

- `PLAYBOOK.md` – this document
- `prospects-template.csv` – the prospect list (open in Google Sheets or Excel)
- `tracker.html` – the weekly dashboard (open in any browser)
- `outreach.html` – builds a personal message for one prospect and opens it in WhatsApp or your email app, ready for you to send
- `mailapp.py` – run `python3 mailapp.py` on your computer and open http://127.0.0.1:8765 to send and read email in the outreach page through your own SMTP/IMAP account. Your settings are kept in `mail.env` on your computer and are never committed. Run `python3 mailapp.py --phone` to use it from your iPhone on the same Wi-Fi and add it to the home screen
- `leadwatch.py` – run `python3 leadwatch.py` to check Google Alerts feeds every 5 minutes for US business owners on LinkedIn and Facebook asking for development or marketing help. It scores each post, pulls any phone number or email from it, writes a draft reply and emails you an alert. A phone number routes to WhatsApp and an email to your mail account; you press send
- `bizfinder.py` – the app's "Find businesses" page. Lists businesses in one US city from OpenStreetMap that have no website, or a website with SEO and marketing problems, and writes a message and a short call script for each. Confirm each one on Google before you pitch
- `deploy/setup.sh` and `.github/workflows/deploy.yml` – install the app on an Ubuntu server (AWS EC2) with HTTPS, so it works from your phone on mobile data. The server login is stored as GitHub repository secrets

Every source and tool here is free to use: no freelance marketplaces, no paid subscriptions, no ads.

All lead counts below are estimates for one person working about 60–90 minutes a day. Replace them with your own numbers after two weeks of tracking.

---

## 1. Lead sourcing: the 15 best places

Contact details come only from what people publish themselves: their profile, their company website, or a reply to your message. Do the searching by hand; automated scraping breaks the terms of LinkedIn, Facebook and X and gets accounts restricted.

| # | Place | ICP | How to find them | How to get the contact | Leads/week |
|---|---|---|---|---|---|
| 1 | **LinkedIn people search** | A, B | Filters: title `Founder OR COO OR "Head of Operations"`, company size 11–200, industry from the ICP, "Posted on LinkedIn" in last 30 days | Connection request with a note, then DM. Email from the company website's contact or team page | 30–50 |
| 2 | **LinkedIn post search** | A, B | Search posts, sort by latest: `"looking for a developer"`, `"recommend a developer"`, `"anyone built" AI`, `"need help automating"` | Comment with one useful point, then DM the author | 5–10 |
| 3 | **LinkedIn Jobs** | A | Companies advertising `data entry`, `customer support representative`, `operations assistant`, `AI automation` roles. A manual-work hire is a signal they could automate instead | Find the founder or ops lead on the company page, DM them | 15–25 |
| 4 | **Google search for public requests** | A, B | Search with the Tools filter set to "Past week": `site:linkedin.com/posts "looking for a developer"`, `site:x.com "need a developer"`, `"request for proposal" chatbot`, `"we are looking for" "automation" freelancer OR contractor` | Open the post, reply there, then DM or use the email on their site | 5–10 |
| 5 | **X (Twitter) advanced search** | B | `"looking for a developer" OR "need a developer" OR "technical cofounder" -filter:links`, latest tab; also `"hiring" freelance (python OR nextjs)` | Reply publicly first, then DM | 5–10 |
| 6 | **Facebook groups** | A, C | Join 8–10 groups: agency owners, e-commerce sellers, SaaS founders, your city's business owners. Search inside each group: `developer`, `website`, `automation`, `chatbot`, `recommend` | Answer in the thread, then Messenger. Never post an ad in the group | 5–15 |
| 7 | **Reddit** | A, B | r/forhire (`[Hiring]` posts), r/startups, r/SaaS, r/smallbusiness, r/Entrepreneur, r/automation. Search `hiring developer`, `how do I automate` | Helpful public answer, then a chat request if they ask for more | 3–8 |
| 8 | **Product Hunt and Indie Hackers** | B | New launches by solo or non-technical founders; products with bug complaints in the comments | Founder's X or LinkedIn handle is on the launch page | 5–10 |
| 9 | **Wellfound (AngelList) and YC "Work at a Startup"** | B | Startups of 1–10 people advertising contract or first-engineer roles | Founder is named on the listing; contact through the platform or LinkedIn | 10–15 |
| 10 | **Funding announcements** | B | Free startup news (TechCrunch, local tech press), LinkedIn search `"excited to announce" seed`. Recently funded teams hire within weeks | Founder LinkedIn DM plus email from the company site | 10–20 |
| 11 | **Clutch and agency directories** | A | Marketing and design agencies with 10–50 staff and no development team. Pitch white-label development and AI builds for their clients | Contact form or the founder's LinkedIn | 15–25 |
| 12 | **Google Maps** | C | `[service] in [city]`; pick businesses with no website, a broken one, or under 4.3 stars | Phone number and website are on the listing | 30–50 |
| 13 | **Slack and Discord communities** | A, B | Automation communities (n8n, Make, Zapier), founder communities, operations communities. Watch the help and jobs channels | Answer in the channel, then DM | 3–6 |
| 14 | **Hacker News monthly threads** | B | "Ask HN: Freelancer? Seeking freelancer?" and "Who is hiring?", posted on the first of each month. Post your own entry too | Email address is in each post | 3–5 a month |
| 15 | **Events** | A, B | Meetup and Luma: AI, startup and small-business events in your city or online. Speakers and attendees are usually listed | Talk to them there or connect on LinkedIn the same day | 5–10 per event |

**Where to start:** sources 1, 3, 6 and 12 for the first two weeks. Add others only once those four run as a daily habit.

**Daily routine (60–90 minutes):**

1. 20 min – add 10 new prospects to the list from one source
2. 20 min – send 10 first messages
3. 15 min – send the follow-ups that are due
4. 15 min – answer replies and comment on 3 prospects' posts
5. 5 min – update the tracker

---

## 2. Prospect list

### Fields (see `prospects-template.csv`)

| Field | What goes in it |
|---|---|
| Date added | When you found them |
| Name / Role | The decision-maker, not a generic inbox |
| Company / Website | |
| Industry / Size | Staff count from LinkedIn |
| ICP | A, B or C |
| Source | Which of the 15 places |
| Profile URL | LinkedIn, X or Facebook |
| Email | Only if published on their site or profile |
| Trigger | The specific reason to contact them now |
| Pain (their words) | A phrase copied from their post, job ad or review |
| Score | 1–10 from section 3 |
| Status | New, Contacted, Replied, Call booked, Proposal, Won, Lost |
| Last touch / Next touch | Dates |
| Notes | |

A prospect without a trigger does not go on the list. The trigger is what makes the first message personal.

### 20 example company types that fit

These are profiles to search for, with the search that finds real ones. Real company names have to come from a live search on the day, because a fit depends on a current trigger.

| # | Company type | Why it fits | How to find them |
|---|---|---|---|
| 1 | Marketing agency, 15–40 staff, hand-built client reports | Hours of repeat reporting every month | Clutch; LinkedIn Jobs `reporting analyst` at agencies |
| 2 | Recruitment agency, 10–50 staff | CV screening and candidate emails are manual | LinkedIn search, industry Staffing and Recruiting |
| 3 | Real-estate brokerage with 20+ agents | Slow lead follow-up loses deals | Google Maps; Facebook real-estate groups |
| 4 | Shopify brand, $1M–$10M revenue | Support inbox full of "where is my order" | Store sites with no chat or slow replies; e-commerce Facebook groups |
| 5 | Dental or clinic group, 3+ locations | Phone booking and reminders done by staff | Google Maps; reviews mentioning "couldn't get through" |
| 6 | Accounting firm, 10–40 staff | Document collection and data entry | LinkedIn Jobs `bookkeeping assistant` |
| 7 | Law firm, 5–30 lawyers | Client intake and document drafting | LinkedIn Jobs `legal assistant`, `intake specialist` |
| 8 | Freight or logistics broker | Quotes and tracking updates by email | LinkedIn search, industry Logistics, size 11–200 |
| 9 | Insurance brokerage | Quote comparison and renewals by hand | LinkedIn Jobs `insurance admin` |
| 10 | Property management company | Tenant requests and maintenance tickets | Google Maps reviews mentioning slow responses |
| 11 | Online course or coaching business | Student questions and onboarding | X and Facebook creator groups |
| 12 | B2B SaaS with fewer than 20 staff and no AI feature | Competitors are shipping AI features | Product Hunt; their changelog |
| 13 | Non-technical founder who just raised pre-seed | Money and a deadline, no engineer | LinkedIn `"excited to announce" pre-seed`; startup news |
| 14 | Founder with a Bubble or no-code prototype | Has hit the limits of no-code | Indie Hackers; r/nocode; X search `outgrown bubble` |
| 15 | Startup whose developer just left | Urgent, already has a budget | X and LinkedIn posts `our developer left` |
| 16 | Accelerator cohort company | Demo day is a fixed date | Accelerator websites list each batch |
| 17 | Design agency with no developers | Needs a white-label build partner | Clutch; Dribbble agency profiles |
| 18 | Call-centre or support outsourcer | Wants AI voice or chat agents | LinkedIn Jobs `voice agent`, `call centre` |
| 19 | Home-services company (HVAC, roofing), 10+ staff | Missed calls and slow quotes | Google Maps; local Facebook groups |
| 20 | Local business with no website or an old one | Clear, fast, low-cost fix | Google Maps listings with no website link |

---

## 3. Lead scoring

Start every lead at **5**. Add 1 for each high-intent signal, subtract 1 for each red flag. Minimum 1, maximum 10.

**High-intent signals (+1 each)**

1. They publicly asked for help in the last 14 days (post, job ad, group question)
2. There is a clear trigger: funding, a developer leaving, a launch date, a bad review, hiring for manual roles
3. You are talking to the person who decides and pays
4. A budget is stated or evident (funded, revenue visible, has paid for outside help before)
5. They describe a specific problem with a deadline

**Red flags (−1 each)**

1. No budget, "equity only", or a price far below the work
2. Vague scope: "need an app like Uber", "AI expert needed"
3. Wants free work, a free trial build or a long unpaid test
4. You cannot reach the decision-maker
5. A reputation for not paying, or the job asks you to attend client calls or interviews under someone else's name

**What to do with the score**

| Score | Action |
|---|---|
| 8–10 | Contact today with a fully personal message and a short Loom video |
| 5–7 | Standard sequence from sections 4 and 5 |
| 1–4 | Skip |

### Scoring prompt (paste into any AI chat)

```
You are a sales operations analyst. Score this lead from 1 to 10 for a freelance
engineer who sells AI automation, custom software (Python, JS, PHP, LLMs) and SEO.

Method: start at 5. Add 1 for each signal present, subtract 1 for each red flag.
Minimum 1, maximum 10.

Signals: (1) asked for help publicly in the last 14 days, (2) clear trigger such as
funding, a developer leaving, a launch date, a bad review or hiring for manual roles,
(3) contact is the decision-maker, (4) budget stated or evident, (5) specific problem
with a deadline.

Red flags: (1) no budget or equity only, (2) vague scope, (3) wants free work,
(4) decision-maker unreachable, (5) a reputation for not paying, or asks the
freelancer to pose as someone else.

Return exactly:
Score: X/10
Signals found: ...
Red flags found: ...
Missing information: ...
Best angle for the first message: one sentence
Action: contact today / standard sequence / skip

Lead details:
[paste the profile, post, job ad or website text here]
```

---

## 4. First messages

Fill every `{…}` from the prospect's own post, job ad or website. If you cannot fill `{trigger}` with something true and specific, do not send the message. Only mention past work you have really done.

### Cold emails

**Email 1 – hiring for manual work (ICP A)**

> Subject: your {job title} opening
>
> Hi {first name},
>
> I saw {company} is hiring a {job title}. From the ad, a lot of that role is {task from the ad}.
>
> Much of that can be automated so the new hire handles only the exceptions. I build that kind of thing: it reads the incoming {emails/forms/documents}, does the routine part, and flags anything unusual for a person.
>
> Worth a 15-minute call to see whether it fits your setup?
>
> {your name}
> Aliprogrammers LLC

**Email 2 – support overload (ICP A, e-commerce)**

> Subject: {company} support replies
>
> Hi {first name},
>
> I asked a question on {company}'s site and noticed {what you observed, e.g. no chat, a reply the next day}.
>
> Most stores get the same few questions: order status, returns, sizing. I build assistants that answer those from your own order data and policies, and hand anything else to your team.
>
> Would it help if I sent a two-minute video showing how it would work on your store?
>
> {your name}
> Aliprogrammers LLC

**Email 3 – just funded (ICP B)**

> Subject: congrats on the raise
>
> Hi {first name},
>
> Congratulations on the {round}. I read that the next step is {goal from the announcement}.
>
> I'm a full-stack engineer who builds first versions for founders: Python or Node backend, React front end, AI features where they help. I work in weekly demos, so you always see where things stand.
>
> If engineering capacity is the bottleneck, do you have 15 minutes this week?
>
> {your name}
> Aliprogrammers LLC

**Email 4 – outgrown no-code (ICP B)**

> Subject: {product} and Bubble
>
> Hi {first name},
>
> I saw your post about {product} hitting limits on {no-code tool}: {their words}.
>
> I've moved products like this to real code without stopping the business. The usual approach is to rebuild the part that hurts first and leave the rest running.
>
> Happy to look at your setup and tell you honestly whether a rebuild is worth it yet. Want to send me a link?
>
> {your name}
> Aliprogrammers LLC

**Email 5 – agency partner (ICP A, white-label)**

> Subject: dev work for {agency} clients
>
> Hi {first name},
>
> {Agency}'s work for {client or project from their portfolio} is strong. I noticed you don't list development or AI builds as a service.
>
> When a client asks for a custom tool, chatbot or integration, I can build it under your brand. You keep the client relationship and the margin.
>
> Is that something your clients ask for? If so, I can send two short examples.
>
> {your name}
> Aliprogrammers LLC

### LinkedIn DMs

**DM 1 – they posted about a problem**

> Hi {first name}, saw your post about {problem in their words}. I build automations for exactly that. One thing that usually works: {one specific tip}. Happy to explain how I'd set it up for {company} if useful.

**DM 2 – they are hiring a developer**

> Hi {first name}, I saw {company} is looking for a {role}. I'm a freelance full-stack engineer (Python, React, LLMs). If you'd consider a contractor while you hire, I can start on {the thing in the job ad} this week. Want to see similar work?

**DM 3 – after connecting, no pitch**

> Thanks for connecting, {first name}. I'm curious: at {company}, which task eats the most hours every week that nobody enjoys doing? I ask because that's usually the first thing I automate for teams your size.

**DM 4 – founder who launched**

> Hi {first name}, I tried {product} after your launch. {Honest compliment}. I also hit {specific bug or rough edge}. I'm a full-stack engineer; if you want a second pair of hands for fixes or the next feature, I'd be glad to help.

**DM 5 – local business (also works on Facebook or WhatsApp)**

> Hi {first name}, I was looking at {business} on Google and noticed {specific issue: no website link, site broken on mobile, competitor ranking above}. That's likely costing you calls. I fix this for local businesses. Want me to send a short note on what I'd change?

---

## 5. Six-touch follow-up sequence

Day 0 is the first message from section 4. Stop the moment they reply, and stop for good if they say no.

| Touch | Day | Channel | Angle | Message |
|---|---|---|---|---|
| 1 | 3 | Same as first message | Short nudge | "Hi {first name}, bringing this back up in case it got buried. Still happy to send that {video/outline} if {problem} is on your list." |
| 2 | 7 | Other channel (email ↔ LinkedIn) | Give something useful | "Hi {first name}, one idea you can use whether or not we talk: {specific tip for their problem}. It usually saves {realistic result}. Glad to walk through it." |
| 3 | 12 | Social | No message. Leave a real comment on their latest post | (comment only) |
| 4 | 18 | Email | Show, don't tell | "Hi {first name}, I recorded a two-minute video of how I'd handle {problem} at {company}: {link}. No call needed; tell me if it's off the mark." |
| 5 | 25 | LinkedIn | Lower the ask | "Hi {first name}, quick one: is {problem} something you're handling this quarter, or should I check back later? Either answer is fine." |
| 6 | 35 | Email | Polite close | "Hi {first name}, I'll stop here so I don't crowd your inbox. If {problem} comes back up, just reply to this and I'll pick it up. Good luck with {their goal}." |

Rules: every touch brings a new angle and never repeats "just following up". Keep each under 60 words. Put the next touch date in the prospect list as soon as you send one.

---

## 6. Lead magnet

**Format:** a one-page scorecard (PDF or Google Sheet) plus an optional 15-minute review call.

**Title:** *The Manual Work Audit: find the 5 tasks costing your team the most hours, and which ones AI can take over*

**Problem it solves:** owners know they should "use AI" and don't know where to start. In 20 minutes this gives them a ranked list.

**Outline**

1. **List it** – a table to write down every repeated task: who does it, how often, minutes each time
2. **Cost it** – a built-in calculation: hours per month × hourly cost = monthly cost of each task
3. **Score it** – four yes/no questions per task: Is it rule-based? Is the input digital? Does it happen weekly or more? Is a small error tolerable?
4. **Rank it** – tasks with 3–4 yes answers and the highest cost go to the top
5. **Next step** – for each of the top 5: the kind of automation that fits (chat assistant, document reader, data sync, report generator) and a rough effort level
6. **Offer** – "Send me your filled-in sheet and I'll reply with what I'd automate first and what it would take. Free."

### Landing-page copy

> **Find the 5 tasks costing your team the most hours**
>
> A free 20-minute scorecard that shows which of your team's repeated tasks can be handed to AI, and which ones aren't worth it yet.
>
> **You'll get**
> - A simple sheet to list and cost every repeated task
> - Four questions that tell you whether a task is ready to automate
> - A ranked top-5 list you can act on this month
>
> **Who it's for:** owners and operations leads of teams with 10–200 people who are tired of hearing "use AI" without being told where.
>
> **[ Send me the scorecard ]** (name, work email)
>
> No sales sequence. One email with the scorecard, and one a week later asking how it went.
>
> *Built by a software engineer who builds these automations for a living.*

**Where to promote it:** pin it on your LinkedIn and X profiles, link it in touch 2 of the follow-up sequence, and share it as an answer in Facebook groups and Reddit threads when someone asks where to start with AI.

---

## 7. Tracking and optimisation

Open `tracker.html`, add one row per channel per week.

**Metrics**

| Metric | How it is calculated | Rough target for cold outreach |
|---|---|---|
| Leads found | Count of prospects added to your list | 50 a week |
| Messages sent | Count of first messages | 50 a week |
| Reply rate | Replies ÷ messages sent | 8–15% |
| Booked-call rate | Calls booked ÷ replies | 20–30% |
| Close rate | Deals won ÷ calls | 20–30% |
| Cost per lead | (Money spent + hours × your hourly value) ÷ replies | Compare channels against each other |
| Revenue per hour | Revenue won ÷ hours spent on the channel | The deciding number |

The targets are common rules of thumb. Your own first four weeks are the real baseline.

**How to choose the channel to double down on**

1. Wait until a channel has at least 50 messages sent; below that the numbers are noise.
2. Rank channels by booked calls per hour spent, and by revenue per hour once deals close.
3. Move half the time from the worst channel to the best one. Keep one small experiment running.
4. Reply rate under 5% after 50 messages means the targeting or the first line is wrong. Change one of them and test again.
5. Good reply rate with few calls means the call to action is too heavy. Ask for something smaller.

### Weekly review prompt (paste into any AI chat every Friday)

```
You are a growth analyst. Here are my lead-generation numbers for this week and
the previous weeks, by channel:

[paste the table exported from tracker.html]

1. Which channel produced the most booked calls per hour spent?
2. Where is the biggest drop: sent to reply, reply to call, or call to deal?
3. What is the single most likely cause of that drop?
4. Give me one change to test next week, and the number that would show it worked.
5. Which channel should get more time and which should get less?
Keep the answer under 200 words. Do not draw conclusions from any channel with
fewer than 50 messages sent; say so instead.
```
