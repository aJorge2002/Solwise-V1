# Flagship homepage: design spec (2026-12-09)

Scope: the public homepage (`/`) only, plus its nav and footer, and the founder title. The signed-in app, business
logic, databases and other public pages are unchanged. Nothing is deployed.

## Research: patterns adopted (adapted, not copied)
1. **Product UI as the hero image (Linear).** Headline left-aligned at ~64-80px, tight tracking, the real-looking
   product window directly beneath. Solwise: the hero visual *is* the signature demo, built in HTML/CSS, not an image.
2. **One geometric brand motif (Vercel's triangle).** Solwise: the S mark's 23° diagonal becomes a directional light
   blade, used twice only (hero atmosphere, closing composition).
3. **Product layered over atmosphere (Stripe).** A restrained navy-to-electric-blue light field behind the product,
   never behind text blocks.
4. **Single focal CTA + quiet nav with dropdowns (Ramp, Decagon).** One periwinkle primary, one ghost secondary.
5. **Workflow as narrative (Clay).** Two connected paths with a signal travelling between stages, each stage saying
   what data it hands on.
6. **Motion confined and purposeful (Raycast).** Motion lives in the demo, the workflow and the dropdowns; text never
   waits for animation.

## Tokens
bg #080E19 · bg-2 #0D1424 · surface #131D30 · text #F5F7FC · text-2 #A9B5CC · muted #73829D (on bg only, 4.9:1) ·
electric #1455F5 (logo blue #0B4BE6 kept in the mark) · CTA #94B2FF on ink #080E19 · line rgba(148,178,255,.12) ·
good #5FD4A0 · warn #F2C46D. Type: Inter (already self-hosted, 400-700). Display 700, -0.035em; body 17/1.6.
Tabular numerals on every figure. Width 1240px; section rhythm 128px desktop / 88px mobile.

## Page architecture
A Hero + signature demo (one composition) · D Three editorial capability sections (the sales journey,
alternating) · E Agent experience (the support journey, two scenarios) · C Connected workflows (both journeys side
by side, as a summary once each is understood) · F Credibility (NVIDIA Inception, operating principles, founder) ·
Free client report (existing form) with the owner's free brief as a quieter second offer · G Closing with logo
motif · H Footer.

2026-12-09: C moved after D and E. Placed straight after the demo it repeated the sales path and named the support
path before the page had explained it. Feature 03 was retitled ("Keep every customer in one record") so "connected"
is not said twice.

Site-wide: every Solwise public page (`_public_base.html`, not an agency's branded pages) uses the flagship nav,
footer and dark tokens. `data-theme-lock` keeps the public site dark whatever theme a visitor saved in the app.

## Motion system
Durations: hover 150ms · dropdown 180ms · state 240ms · entrance 520ms · demo beat 600ms.
Easing: out `cubic-bezier(.16,1,.3,1)`, in-out `cubic-bezier(.65,0,.35,1)`. Transform/opacity only. No springs.
Reveals: 14px rise, major compositions only, content visible without JS (`.js` gate).
`prefers-reduced-motion`: no autoplay, no travel, no reveals; every state reachable by clicking.

## Signature demo state machine
Stages (2.8s each, ~17s loop): 1 Discover (rows enter) → 2 Qualify (evidence + fit) → 3 Draft (message reveals,
sources) → 4 Review (waiting for OK → approved, "nothing sent in this demo") → 5 Client (deal moves to Won) →
6 Invoice (draft → ready; never "paid"). Controls: play/pause, replay, stage rail (click = jump + pause).
Pauses offscreen (IntersectionObserver) and when the tab is hidden. All data fictional and labelled.
No network, no API, no storage.

## Agent demo
Scenario A: answer from business facts + CRM label and deal move. Scenario B: refund request → handed to a person,
no reply written. Mirrors `automations/agents.py` rules 4, 8 and the "use only what the business told you" rule.

## Budget
No new dependencies. One CSS file (~30 KB raw), one deferred JS file (~10 KB raw), no images added beyond existing
assets. Fixed demo height to keep CLS ~0.
