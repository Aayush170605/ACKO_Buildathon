# Product note: ClaimDesk

Name: Aayush Sharma

## 1. Who I'm building for

**The customer:** Arjun, 34, standing on the side of the road an hour after someone rear-ended his i20 at a signal. His hands are still shaky. The last thing he can handle right now is a 20-field form, a document list he has to guess at, or a phone queue. He wants three answers fast: *Am I covered? What will I get? What do I do next?*

**The ops person:** Priya, a claims surveyor working claim 200 of her day. She doesn't need another dashboard — she needs to tell, at a glance, which of these 200 deserve her next 10 minutes and which the engine already settled. Every unnecessary click she makes is multiplied by 200.

## 2. My bet

**Radical payout transparency, before the customer commits.** A typical claim form hides the money: the customer files blind, waits, and finds out late that the payout was smaller than expected. ClaimDesk flips this — as the customer types estimate lines, the live payout breakdown appears line by line: `Rear bumper (plastic) ₹8,000 → −50% → ₹4,000`, each with a plain-words "why?", ending in "You'll likely receive ₹5,250 · Cashless at this garage ✓".

You'll see it in the app: (a) the live payout card in the filing flow, before Submit; (b) the honest NCB advisory — "Claiming ₹3,500 would cost you ₹4,500 in no-claim bonus at renewal. Many people pay small repairs themselves." An insurer that tells you when *not* to claim is the moment people remember.

## 3. My two screens

**Customer — File a claim** (the important thing: the live payout card)

```
┌─────────────────────────────────────────┐
│ 1 · Find your policy   [MP-1001 ▾ demo]  │
│    ✓ Arjun · Hyundai i20 · IDV ₹6,50,000 │
├─────────────────────────────────────────┤
│ 2 · What happened?                      │
│ 3 · Repair estimate                     │
│   Rear bumper (plastic) ₹8,000  why?    │
│     → −50% depreciation        ₹4,000   │
│   Paint ₹3,000 → −25% why?     ₹2,250   │
│   Deductible why?              −₹1,000   │
│   ── You'll likely receive  ₹5,250 ──    │
│   Cashless at this garage ✓              │
│ 4 · Documents  ✓RC ✓DL ✓Estimate ✓Photos│
│        [ Submit — enabled only ]         │
└─────────────────────────────────────────┘
```

**Ops — Claims queue** (the important thing: the engine's verdict on every row, sorted by SLA urgency)

```
┌──────────────────────────────────────────────────────┐
│ Needs action 7 │ Docs 4 ⚠1 │ Manual 2 │ Senior 1 │ … │
├──────────┬──────┬────────┬────────────────┬──────────┤
│ CL-0201  │ MP-  │ docs   │ —              │ ⚠ 14h    │
│ CL-0204  │1006  │ pending │ R6: ₹3,500 <   │ 3d left  │
│          │      │ NCB adv │ NCB ₹4,500     │          │
│ CL-0202  │ MP-  │ manual │ R5: early claim │ ⚠ 6h     │
│ CL-0203  │1003  │ senior │ R4: theft       │ 2d left  │
└──────────┴──────┴────────┴────────────────┴──────────┘
```

## 4. My assumptions

1. **"Or let the garage add them" (estimate lines):** the brief allows the garage to add estimates. I assume the customer is the only actor in Level 1 and enters the garage's estimate themselves — with the live payout preview making that safe — rather than building a third garage-facing flow now.
2. **Customer identity:** no login exists in the data kit. I assume policy number + vehicle registration is sufficient identification for filing and tracking in this buildathon, since the data is synthetic and there is no real authentication surface to test.
3. **Ops actor identity:** I assume a named surveyor chosen from a fixed dropdown is an acceptable stand-in for auth, and that the audit trail's job is to record *who* decided, not to verify them. Trisha (health-insurance-only) is shown but locked out on purpose, to make the human-in-the-loop rule visible.

*Bonus — SLA "now":* I assume the SLA job's on-demand `now` parameter is authoritative when given (used by the judges), while the scheduled job uses real IST time.
