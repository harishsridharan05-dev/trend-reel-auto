## AI reel playbook: how trend-based AI reels are made

This is how short AI story reels that do well on Instagram in India are built. Follow it.

### 0. A story, not an ad (the most important rule)
People scroll past ads and stop for stories. The reel must feel like something a creator or a student posted, not a commercial.
- **Show, don't tell.** The brand's message comes from what *happens* to the characters, never from a character explaining the product. Nobody lists features, benefits or "how it works".
- **Characters talk to each other, not to the viewer about the brand.** Talking to camera is only for a vlog-style trend, and even then they talk about their life, not the product.
- **The brand is part of the world, not the hero.** The VR lab (or the app, the product) is simply where the story happens or what a character does. Mention the brand name at most once, casually, or not at all.
- **No slogans.** No taglines in dialogue or on-screen text, no "so when it's real, I'm ready" morals, no rhetorical questions to the audience.
- **The ending is an emotion, not a pitch:** a twist, a laugh, a quiet proud moment, a friend's reaction. The viewer should *feel* the brand's point and get it on their own.
- **Test:** if you deleted the brand entirely, would it still be a story worth watching? If not, rewrite it.

### 0b. Funny, relatable, and worth knowing
When the brand's content strategy asks for funny and informative reels, every reel does both:
- **Relatable first:** a moment the audience instantly recognises from their own life ("this is so me"), played for a laugh.
- **One real takeaway:** the viewer leaves knowing one true, useful thing, woven into the story, not lectured. Take it from the brand's key facts or from everyday training life (how practice builds confidence, what a first clinical posting is like). Never medical advice, never an invented statistic.
- The takeaway lands through the story (what a character does, a time label, a callback), not through a character explaining it to camera.

### 1. Start from the trend, not the product
- Name the **trend mechanic** first: is it an event (a match, a festival, the monsoon, exam results), a meme format (POV, "nobody: / me:", expectation vs reality, "things that just make sense"), a mood or aesthetic, or a viral catchphrase?
- The trend must be recognisable **in the first 2 seconds** from what we see and hear: the TV showing a match (no logos), rain on the window, diyas being lit, the meme's set-up line said out loud.
- Then find a **real moment in the audience's life** the trend connects to (see the profile's example situations: e.g. no snacks before the match for a delivery app; nerves before a first real procedure for a clinical-training brand). The story is about that moment and the people in it; the brand is part of how it turns out.
- Pick the format by trend type: event → `pov_skit` or `character_vlog`; meme format → recreate the meme's structure with our characters; mood or aesthetic → `cinematic_reveal`; a cute or absurd idea → `talking_object`; a dramatic situation → `mini_drama`.

### 2. Story shape (20-26 seconds, 3 shots)
- **Shot 1 – setup / hook (0-7 s):** open **mid-action, already talking**, inside a real situation. No establishing shots, no slow walk-ins, no "hi guys". The trend's set-up lands here, and a stake appears (a worry, a dare, a bet, a deadline).
- **Shot 2 – turn:** something unexpected: time jumps ("that night…"), we see what a character is secretly doing, or the situation escalates. The brand can appear here as part of the world (e.g. a student alone in the VR lab at midnight, trying again), never explained.
- **Shot 3 – payoff:** the stake is resolved with a twist or a callback to shot 1's line, and a clear human reaction (a laugh, a proud grin, a friend's double take). End on the reaction. The meaning is understood, not said.
- Small time and place labels as on-screen text are good storytelling ("11:48 PM", "Next morning, ward 3"); slogans are not.
- One location, or two closely linked ones (sofa → front door). One situation. One joke.

### 3. Characters (casting)
- 1-2 fictional characters, Indian, matching the brand's audience (e.g. flatmates and young professionals; or medical and nursing students, interns, faculty). For `talking_object`, one cute 3D object from the brand's world with a face and no packaging or logo.
- Give each character a **first name, age, a distinctive look** (hair, one solid clothing colour, one accessory) and a **voice** (pitch, energy, accent: "young woman, bright fast Indian-English voice"). This exact text is repeated in every shot so the AI draws and voices the same person each time.
- Contrast helps comedy: the panicker and the calm one, the dramatic one and the deadpan one.
- Plain clothes only (no names, numbers, crests, team kits or printed graphics).

### 4. Dialogue and voice
- The characters' own voices come from the video model, with lip-sync. There is no separate narrator in a story reel.
- **One line per shot, one speaker, 10-15 words**, so it is said in about 4-5 seconds and the shot has no dead air. Short, punchy and conversational, in the brand's reel language (follow it exactly: if it says English only, no Hinglish words at all).
- Write how each line is said in `delivery` (panicked and fast; smug and slow; whispering; shouting with joy). Delivery is half the joke.
- The line starts **right as the shot starts** and is finished by about second 6. The last line is the punchline.
- Mention the brand by name at most once, naturally (e.g. "see you at the VR lab" or "just order it"), or not at all. Never an ad read, never a feature list, never a moral.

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
- The product tacked on at the end, **or the opposite: a reel that is an ad** (feature explanations, a character pitching to camera, slogans on screen, a moral in the last line).
