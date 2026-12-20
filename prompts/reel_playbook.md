## AI reel playbook: how trend-based AI reels are made

This is how short AI story reels that do well on Instagram in India are built. Follow it.

### 1. Start from the trend, not the product
- Name the **trend mechanic** first: is it an event (a match, a festival, the monsoon, exam results), a meme format (POV, "nobody: / me:", expectation vs reality, "things that just make sense"), a mood or aesthetic, or a viral catchphrase?
- The trend must be recognisable **in the first 2 seconds** from what we see and hear: the TV showing a match (no logos), rain on the window, diyas being lit, the meme's set-up line said out loud.
- Then find the **everyday problem the trend creates** for the brand's audience (see the profile's example situations: e.g. no snacks before the match for a delivery app; nerves before a first real procedure for a clinical-training brand). The brand fixes that problem. That is the story.
- Pick the format by trend type: event → `pov_skit` or `character_vlog`; meme format → recreate the meme's structure with our characters; mood or aesthetic → `cinematic_reveal`; a cute or absurd idea → `talking_object`; a dramatic situation → `mini_drama`.

### 2. Story shape (20-26 seconds, 3 shots)
- **Shot 1 – hook (0-7 s):** open **mid-action, already talking**. No establishing shots, no slow walk-ins, no "hi guys". The first line states the problem or the trend's set-up.
- **Shot 2 – problem / escalation:** it gets worse or funnier, and the fix starts, shown the way the brand rules describe (e.g. ordering on a phone with the screen hidden; putting on a VR headset in the practice lab).
- **Shot 3 – payoff:** the problem is solved because of the brand, with a punchline line and a big, clear reaction (cheering, a relieved laugh, a smug look to camera). End on the reaction.
- One location, or two closely linked ones (sofa → front door). One situation. One joke.

### 3. Characters (casting)
- 1-2 fictional characters, Indian, matching the brand's audience (e.g. flatmates and young professionals; or medical and nursing students, interns, faculty). For `talking_object`, one cute 3D object from the brand's world with a face and no packaging or logo.
- Give each character a **first name, age, a distinctive look** (hair, one solid clothing colour, one accessory) and a **voice** (pitch, energy, accent: "young woman, bright fast Indian-English voice"). This exact text is repeated in every shot so the AI draws and voices the same person each time.
- Contrast helps comedy: the panicker and the calm one, the dramatic one and the deadpan one.
- Plain clothes only (no names, numbers, crests, team kits or printed graphics).

### 4. Dialogue and voice
- The characters' own voices come from the video model, with lip-sync. There is no separate narrator in a story reel.
- **One line per shot, one speaker, 10-15 words**, so it is said in about 4-5 seconds and the shot has no dead air. Short, punchy, conversational Indian English; light Hinglish ("yaar", "bas", "arre") is fine.
- Write how each line is said in `delivery` (panicked and fast; smug and slow; whispering; shouting with joy). Delivery is half the joke.
- The line starts **right as the shot starts** and is finished by about second 6. The last line is the punchline.
- Mention the brand by name at most once, naturally (e.g. "practised it at the MediSim VR lab" or "ordered on Zepto"), never as an ad read.

### 5. Sound
- Every shot has its own scene sound: describe it in `sound` (TV commentary murmur and crowd, rain on the window, doorbell, chips crunching, pressure cooker whistle). It makes the shot feel real.
- No music inside the shots; code adds one royalty-free track quietly under the whole reel. Pick `music_mood` to match the story: upbeat (wins, matches), funny (skits), dramatic (mini-drama), festive (festivals), chill (rain, late night, aesthetic).
- Never a commercial song, never a trending audio that belongs to someone else.

### 6. Continuity between shots (no gaps, no jumps)
- Each shot that continues the scene starts **exactly where the last one ended**: same people, same clothes, same place, same light, same positions. Set `continues_previous` true and describe the opening pose to match.
- Cut on action or on a reaction, never in the middle of a line.
- Keep each shot's action simple and continuous (one or two movements), so it isn't cut off. Avoid fine precision the model gets wrong: tapping or typing on a phone with a nose, chin or toes, close-up finger work on screens, hands passing small objects between people.
- If the AI feasibility judge left a production note, follow it.
- Code trims the dead air before and after each line, so write shots that start with the line, not with a pause.

### 7. What ruins an AI reel
- Disconnected shots of different people or places (a slideshow, not a story).
- Long silences, slow starts, or a shot where nothing happens after the line.
- Characters who never speak, or a narrator talking over strangers.
- Readable text, logos, app screens or labels in the footage; real celebrities or players; dancing.
- The product tacked on at the end instead of solving the problem.
