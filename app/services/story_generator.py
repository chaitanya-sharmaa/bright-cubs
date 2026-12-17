from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import json
import re
import time
from datetime import datetime
from typing import Any, Callable

from google import genai

LogFn = Callable[[str], None]
ProgressFn = Callable[[int, str], None]


def _call_interaction_with_retry_ex(
    client: genai.Client,
    model: str,
    prompt: str,
    temperature: float = 0.85,
    timeout_sec: float = 35.0,
    log: LogFn | None = None,
) -> tuple[str, str]:
    """Call Gemini Interactions API with a hard thread timeout and automatic model fallback."""
    fallback_chain = [model]
    for alt in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        if alt not in fallback_chain:
            fallback_chain.append(alt)

    last_err: Exception | None = None
    for candidate in fallback_chain:
        budget = 25.0 if candidate.startswith("gemini-4") else max(timeout_sec, 50.0)
        gen_cfg: dict[str, Any] = {"temperature": temperature}
        if candidate.startswith("gemini-4"):
            gen_cfg["thinking_level"] = "low"

        def _invoke() -> str:
            resp = client.interactions.create(
                model=candidate,
                input=prompt,
                generation_config=gen_cfg,
                timeout=budget,
            )
            return getattr(resp, "output_text", None) or ""

        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(_invoke)
        try:
            text = future.result(timeout=budget + 3.0)
            pool.shutdown(wait=False)
            if text.strip():
                if candidate != model and log:
                    log(f"Using {candidate} (fast fallback succeeded).")
                return text, candidate
            raise RuntimeError("Empty response from Gemini API.")
        except FutureTimeout:
            pool.shutdown(wait=False, cancel_futures=True)
            last_err = TimeoutError(f"{candidate} timed out after {int(budget)}s (high demand)")
            if log:
                log(f"{candidate} timed out after {int(budget)}s; switching to next model...")
        except Exception as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            last_err = exc
            if log:
                log(f"{candidate} unavailable ({str(exc)[:140]}); switching to next model...")
    raise RuntimeError(f"Gemini script generation failed across all models: {last_err}")


def _extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


def _plan_segments(target_minutes: int) -> list[dict[str, Any]]:
    """Return a balanced segment blueprint to hit the target video duration."""
    if target_minutes <= 2:
        return [
            {"type": "story", "target_words": 150, "scenes": 3},
            {"type": "poem", "target_words": 75, "scenes": 2},
        ]
    if target_minutes <= 10:
        return [
            {"type": "story", "target_words": 420, "scenes": 5},
            {"type": "poem", "target_words": 180, "scenes": 3},
            {"type": "learning", "target_words": 380, "scenes": 4},
        ]

    # Full 30-minute (or custom long) anthology: ~135 spoken words/minute
    total_words = max(1200, int(target_minutes * 135))
    blueprint = [
        {"type": "story", "weight": 0.16, "scenes": 6},
        {"type": "poem", "weight": 0.08, "scenes": 4},
        {"type": "story", "weight": 0.16, "scenes": 6},
        {"type": "learning", "weight": 0.12, "scenes": 5},
        {"type": "story", "weight": 0.16, "scenes": 6},
        {"type": "poem", "weight": 0.08, "scenes": 4},
        {"type": "story", "weight": 0.14, "scenes": 5},
        {"type": "learning", "weight": 0.10, "scenes": 4},
    ]
    segments = []
    for item in blueprint:
        segments.append(
            {
                "type": item["type"],
                "target_words": max(140, int(total_words * item["weight"])),
                "scenes": item["scenes"],
            }
        )
    return segments


def _demo_episode(
    channel_name: str, target_minutes: int, custom_theme: str = ""
) -> dict[str, Any]:
    """Offline fallback anthology used when no Gemini API key is configured yet."""
    date_label = datetime.now().strftime("%B %d, %Y")
    theme_suffix = f" ({custom_theme})" if custom_theme else ""

    demo_segments = [
        {
            "segment_type": "story",
            "title": "Barnaby Bear and the Golden Acorn",
            "moral": "Sharing brings twice the joy",
            "color_theme": "#FF8C42",
            "scenes": [
                {
                    "narration": (
                        "Deep in the Sunny Meadow lived a cheerful little bear named Barnaby. "
                        "Every morning, Barnaby loved exploring under the tall oak trees, waving hello "
                        "to the busy squirrels and singing robins."
                    ),
                    "image_prompt": "Cute cheerful little brown bear waving to squirrels in a sunny colorful meadow under a big oak tree",
                    "setting": "meadow",
                    "characters": ["bear", "bunny"],
                    "prop": "sparkles",
                    "highlight_text": "MEET BARNABY BEAR",
                },
                {
                    "narration": (
                        "One bright Tuesday, Barnaby discovered a shiny golden acorn resting on a mossy stone. "
                        "Just then, little Pip the Squirrel hopped by with an empty basket, looking very sad "
                        "because winter snacks were hard to find."
                    ),
                    "image_prompt": "Cute brown bear holding a shiny golden acorn while a tiny sad squirrel with an empty basket looks on in a magical forest",
                    "setting": "forest",
                    "characters": ["bear", "squirrel"],
                    "prop": "acorn",
                    "highlight_text": "THE GOLDEN ACORN",
                },
                {
                    "narration": (
                        "Barnaby smiled a big warm smile and broke open a basket of sweet berries and shared "
                        "the golden acorn with Pip. Together they had the happiest picnic in the whole forest, "
                        "learning that sharing with a friend makes every moment twice as sweet."
                    ),
                    "image_prompt": "Little bear and happy squirrel having a sunny picnic with berries and a golden acorn surrounded by smiling woodland friends",
                    "setting": "rainbow_garden",
                    "characters": ["bear", "squirrel", "bunny"],
                    "prop": "heart",
                    "highlight_text": "SHARING IS CARING!",
                },
            ],
        },
        {
            "segment_type": "poem",
            "title": "Twinkle Kindness Rhyme",
            "moral": "Small kind words shine bright",
            "color_theme": "#4EA8DE",
            "scenes": [
                {
                    "narration": (
                        "Please and thank you, gentle and bright, "
                        "Like little warm stars in the cozy night. "
                        "Share your toys and give a big smile, "
                        "Kindness travels mile after mile!"
                    ),
                    "image_prompt": "Smiling cartoon stars and happy children sharing colorful blocks in a cozy pastel playroom",
                    "setting": "playroom",
                    "characters": ["duck", "bunny"],
                    "prop": "music_notes",
                    "highlight_text": "PLEASE & THANK YOU!",
                },
                {
                    "narration": (
                        "Help a friend when they trip and fall, "
                        "Kindness is the greatest superpower of all. "
                        "With a friendly wave and a joyful cheer, "
                        "We make every single day happy here!"
                    ),
                    "image_prompt": "Cheerful animal friends holding hands under a bright rainbow in a green park",
                    "setting": "starry_night",
                    "characters": ["owl", "bear", "fox"],
                    "prop": "heart",
                    "highlight_text": "KINDNESS SHINES BRIGHT!",
                },
            ],
        },
    ]

    if target_minutes > 2:
        demo_segments.append(
            {
                "segment_type": "learning",
                "title": "Colors of the Rainbow Garden",
                "moral": "Notice the wonderful colors around us",
                "color_theme": "#6BCB77",
                "scenes": [
                    {
                        "narration": (
                            "Welcome to the Rainbow Garden! Can you spot the color RED? "
                            "Red is the color of juicy strawberries, shiny ladybugs, and big crunchy apples!"
                        ),
                        "image_prompt": "Bright sunny garden with red strawberries, cute red ladybug, and red apples on green grass",
                    },
                    {
                        "narration": (
                            "Now let's look up high for YELLOW and BLUE! "
                            "Yellow is the warm smiling sun and cheerful sunflowers. "
                            "Blue is the wide open sky and the dancing ocean waves!"
                        ),
                        "image_prompt": "Smiling yellow sun over sunflowers and a bright blue sky with fluffy white clouds",
                    },
                ],
            }
        )

    return {
        "episode_title": f"{channel_name}: Kindness Stories & Rhymes for Kids{theme_suffix}",
        "episode_subtitle": f"Daily Kids Storytime — {date_label}",
        "intro_narration": (
            f"Hello wonderful friends! Welcome to {channel_name}! "
            "Get cozy, open your imagination, and let's enjoy today's magical stories, poems, and fun learning together!"
        ),
        "outro_narration": (
            f"What a wonderful adventure we had today on {channel_name}! "
            "Remember to be kind, stay curious, and we'll see you tomorrow for brand new stories. Bye bye!"
        ),
        "thumbnail_prompt": (
            "Vibrant Pixar-style 3D children's storybook cover featuring a cute little bear, "
            "a cheerful squirrel, a glowing open storybook, rainbow, and twinkling stars in a sunny meadow, no text"
        ),
        "tags": [
            "kids stories",
            "moral stories for kids",
            "bedtime stories",
            "nursery rhymes",
            "kids learning videos",
            "poems for kids",
            "preschool learning",
            channel_name.lower(),
        ],
        "segments": demo_segments,
    }


def generate_episode_script(
    settings: dict[str, Any],
    recent_titles: list[str],
    target_minutes: int,
    custom_theme: str = "",
    log: LogFn | None = None,
    on_progress: ProgressFn | None = None,
) -> dict[str, Any]:
    """Generate a complete multi-story, poem, and learning episode script using Gemini."""
    api_key = str(settings.get("gemini_api_key", "") or "").strip()
    channel_name = str(settings.get("channel_name", "Bright Cubs Learning"))
    age_group = str(settings.get("age_group", "2-5 years (toddlers & early English learners)"))
    art_style = str(settings.get("art_style", "Vibrant 3D Pixar family animation"))
    text_model = str(settings.get("gemini_text_model", "gemini-4-hydrogen"))
    if text_model.startswith(("gemini-2.5", "gemini-2.0", "gemini-1.5")):
        text_model = "gemini-4-hydrogen"

    if not api_key:
        if log:
            log("No Gemini API key configured — using built-in offline demo stories.")
        return _demo_episode(channel_name, target_minutes, custom_theme)

    # Explicit 90s timeout prevents hung sockets forever
    client = genai.Client(api_key=api_key, http_options={"timeout": 90_000})
    blueprint = _plan_segments(target_minutes)
    avoid_list = ", ".join(recent_titles[:60]) if recent_titles else "None yet"
    theme_note = (
        f"Today's special theme: {custom_theme}."
        if custom_theme
        else (
            "Choose relatable everyday toddler life & safety lessons (e.g., waiting your turn in line, "
            "buckling up in the car safety seat, brushing teeth, washing hands, sharing toys at the park, "
            "crossing the street with Dad, bedtime routine, saying please and thank you, eating healthy fruit)."
        )
    )

    if log:
        log(f"Planning {len(blueprint)} segments for a ~{target_minutes}-minute Slow English episode using {text_model}...")
    if on_progress:
        on_progress(6, f"Planning {len(blueprint)} stories & rhymes...")

    # Step 1: Plan the full episode outline (ensuring variety and no duplicate stories)
    outline_prompt = f"""
You are the head writer for "{channel_name}", a beloved 3D Pixar-style Slow English kids channel for toddlers aged {age_group} (similar to HT Daily English & Sam Slow English).
Use our consistent recurring theatrical Pixar family cast across stories:
- Milo: adorable 3-year-old chubby-cheeked boy with wild curly ginger-orange hair, huge sparkling teal-blue eyes, bright orange outfit with a tiny blue car print
- Ruby: adorable 3-year-old chubby-cheeked girl with wavy golden-copper hair, yellow oval hair clip on the left, huge blue eyes, white dress with tiny red cherries
- Dad: warm loving young father with short textured dark brown hair, neat trimmed beard, thick expressive eyebrows, navy blue or emerald green polo shirt
- Mom: kind gentle mother with wavy chestnut hair and soft cream cardigan

Create an outline for today's {target_minutes}-minute kids video episode containing exactly {len(blueprint)} distinct segments matching this exact order of types:
{[b["type"] for b in blueprint]}

{theme_note}
NEVER reuse or closely copy any of these past titles: {avoid_list}

Return ONLY valid JSON with this exact schema:
{{
  "episode_title": "Catchy YouTube title (max 85 chars, e.g. 'Dad Teaches Ruby to Buckle Up! | Slow English Stories for Toddlers')",
  "episode_subtitle": "Short cheerful subtitle",
  "intro_narration": "Warm, slow, clear 2-sentence welcome to {channel_name} (25-35 words)",
  "outro_narration": "Warm, slow, clear 2-sentence goodbye encouraging good habits & coming back tomorrow (25-35 words)",
  "thumbnail_prompt": "Close-up expressive 3D Pixar-style movie still of Dad or Mom gently teaching Milo or Ruby an everyday lesson from Story 1, bright saturated colors, huge adorable emotions. No text in image.",
  "tags": ["10 relevant YouTube tags for slow english stories, toddler learning, kids safety lessons, nursery rhymes"],
  "segment_outlines": [
    {{
      "segment_type": "story | poem | learning",
      "title": "Unique charming title",
      "moral": "Short 4-8 word life lesson",
      "color_theme": "#HexColor (bright kid-friendly)",
      "premise": "2-sentence summary of what happens"
    }}
  ]
}}
"""
    # Remember working fast model across segments so we don't re-wait 25s per segment if primary is 503
    active_model_holder = [text_model]

    def _call_smart(prompt_str: str, temp: float = 0.85) -> str:
        res_text, used_model = _call_interaction_with_retry_ex(
            client, active_model_holder[0], prompt_str, temperature=temp, log=log
        )
        active_model_holder[0] = used_model
        return res_text

    outline_text = _call_smart(outline_prompt, temp=0.88)
    outline = _extract_json(outline_text)
    segment_outlines = outline.get("segment_outlines", [])

    # Step 2: Expand each segment into rich, scene-by-scene narration + image prompts
    full_segments: list[dict[str, Any]] = []
    for idx, bp in enumerate(blueprint):
        seg_meta = (
            segment_outlines[idx]
            if idx < len(segment_outlines)
            else {
                "segment_type": bp["type"],
                "title": f"Wonderful Lesson {idx + 1}",
                "moral": "Kindness and patience make every day bright",
                "color_theme": "#FF8C42",
                "premise": "A cheerful everyday toddler learning adventure with Mom and Dad.",
            }
        )
        seg_title = seg_meta.get("title", f"Segment {idx + 1}")
        seg_type = bp["type"]
        target_words = bp["target_words"]
        num_scenes = bp["scenes"]

        seg_pct = 7 + int(((idx + 1) / max(1, len(blueprint))) * 9)
        if on_progress:
            on_progress(seg_pct, f"Writing {seg_type} {idx + 1}/{len(blueprint)}: {seg_title}")
        if log:
            log(
                f"Writing {seg_type} {idx + 1}/{len(blueprint)}: '{seg_title}' "
                f"(~{target_words} words, {num_scenes} scenes)..."
            )

        style_guidance = {
            "story": (
                "Write a heartwarming, everyday toddler Slow English story featuring Milo, Ruby, Mom, or Dad. "
                "Use short, crystal-clear A1/A2 sentences, expressive gentle dialogue, a relatable toddler challenge "
                "(like feeling impatient, forgetting a safety rule, or learning manners), and a warm happy resolution."
            ),
            "poem": (
                "Write a bouncy, rhythmic toddler poem/nursery rhyme with simple rhyming couplets (AABB) "
                "that reinforces good habits, safety, or kindness when read aloud slowly."
            ),
            "learning": (
                "Write an interactive Slow English early-learning mini-lesson (colors, counting, polite words, "
                "body parts, safety signs, or daily routines) where Mom/Dad gently asks toddlers fun questions."
            ),
        }[seg_type]

        seg_prompt = f"""
Write the complete script for segment "{seg_title}" (type: {seg_type}) for toddlers aged {age_group}.
Premise: {seg_meta.get("premise", "")}
Life Lesson/Moral: {seg_meta.get("moral", "")}
Style instructions: {style_guidance}

Requirements:
- Split the segment into EXACTLY {num_scenes} scenes.
- Total narration across all {num_scenes} scenes MUST be approximately {target_words} words (about {max(35, target_words // num_scenes)} words per scene).
- Use warm, simple, clear Slow English suitable for Text-to-Speech (no stage directions like [laughs] or *smiles*, no markdown, only natural spoken words and punctuation).
- For each scene, include:
  - `image_prompt`: concise 20-30 word visual description focused ONLY on action, emotion, and setting (e.g. "Ruby sitting happily in a red car seat while Dad leans in to click her seatbelt"). Do NOT invent different hair or shirt colors (Milo has curly ginger hair/orange shirt; Ruby has wavy blonde hair/white cherry dress; Dad has brown hair/beard/navy polo; Mom has chestnut hair/cream cardigan). Never include text/letters.
  - `setting`: one of `"living_room"`, `"kitchen"`, `"park"`, `"car_ride"`, `"library"`, `"playroom"`, `"meadow"`, `"rainbow_garden"`, `"starry_night"`
  - `characters`: exact list of 1 to 3 characters physically visible in this scene from `["milo", "ruby", "dad", "mom", "bear", "bunny", "squirrel", "duck", "fox", "owl"]` (include `"dad"` whenever Dad appears, never omit visible characters!)
  - `prop`: one of `"acorn"`, `"apple"`, `"heart"`, `"music_notes"`, `"sparkles"`
  - `highlight_text`: short 2-4 word toddler caption banner (e.g. `"WAIT YOUR TURN!"`, `"BUCKLE UP!"`)

Return ONLY valid JSON:
{{
  "scenes": [
    {{
      "narration": "Spoken narration for this scene...",
      "setting": "living_room",
      "characters": ["dad", "milo", "ruby"],
      "prop": "heart",
      "highlight_text": "BE KIND!",
      "image_prompt": "Detailed 3D Pixar-style visual illustration prompt..."
    }}
  ]
}}
"""
        seg_text = _call_smart(seg_prompt, temp=0.82)
        seg_data = _extract_json(seg_text)
        scenes = seg_data.get("scenes", [])
        if not scenes:
            scenes = [
                {
                    "narration": f"Let's enjoy {seg_title}. {seg_meta.get('premise', '')}",
                    "image_prompt": f"{art_style}, {seg_title}",
                }
            ]

        full_segments.append(
            {
                "segment_type": seg_type,
                "title": seg_title,
                "moral": seg_meta.get("moral", ""),
                "color_theme": seg_meta.get("color_theme", "#FF8C42"),
                "scenes": scenes,
            }
        )

    return {
        "episode_title": outline.get(
            "episode_title", f"{channel_name} Daily Stories & Rhymes"
        ),
        "episode_subtitle": outline.get("episode_subtitle", "Daily Kids Storytime"),
        "intro_narration": outline.get(
            "intro_narration",
            f"Hello friends! Welcome to {channel_name}! Let's enjoy today's stories and poems together!",
        ),
        "outro_narration": outline.get(
            "outro_narration",
            f"Thank you for watching {channel_name}! Be kind and see you tomorrow for more stories!",
        ),
        "thumbnail_prompt": outline.get(
            "thumbnail_prompt",
            f"{art_style}, happy cute woodland animals reading a glowing magical storybook under a rainbow",
        ),
        "tags": outline.get(
            "tags",
            ["kids stories", "moral stories", "nursery rhymes", "kids learning"],
        ),
        "segments": full_segments,
    }
