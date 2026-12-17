from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Callable

from google import genai
from google.genai import types

LogFn = Callable[[str], None]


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
) -> dict[str, Any]:
    """Generate a complete multi-story, poem, and learning episode script using Gemini."""
    api_key = str(settings.get("gemini_api_key", "") or "").strip()
    channel_name = str(settings.get("channel_name", "StoryBloom Kids"))
    age_group = str(settings.get("age_group", "3-7 years"))
    art_style = str(settings.get("art_style", "Vibrant children's storybook illustration"))
    text_model = str(settings.get("gemini_text_model", "gemini-2.5-flash"))

    if not api_key:
        if log:
            log("No Gemini API key configured — using built-in offline demo stories.")
        return _demo_episode(channel_name, target_minutes, custom_theme)

    client = genai.Client(api_key=api_key)
    blueprint = _plan_segments(target_minutes)
    avoid_list = ", ".join(recent_titles[:60]) if recent_titles else "None yet"
    theme_note = f"Today's special theme: {custom_theme}." if custom_theme else "Choose fresh, joyful everyday kid themes (friendship, sharing, curiosity, nature, animals, kindness, honesty, seasons)."

    if log:
        log(f"Planning {len(blueprint)} segments for a ~{target_minutes}-minute episode using {text_model}...")

    # Step 1: Plan the full episode outline (ensuring variety and no duplicate stories)
    outline_prompt = f"""
You are the head writer for "{channel_name}", a beloved YouTube channel for kids aged {age_group} (similar in warmth and joy to nursery rhyme & moral story channels).
Create an outline for today's {target_minutes}-minute kids video episode containing exactly {len(blueprint)} distinct segments matching this exact order of types:
{[b["type"] for b in blueprint]}

{theme_note}
NEVER reuse or closely copy any of these past titles: {avoid_list}

Return ONLY valid JSON with this exact schema:
{{
  "episode_title": "Catchy YouTube title (max 85 chars, kid-friendly, mentions stories/rhymes/learning)",
  "episode_subtitle": "Short cheerful subtitle",
  "intro_narration": "Warm 2-sentence welcome to {channel_name} (30-40 words)",
  "outro_narration": "Warm 2-sentence goodbye encouraging kindness & coming back tomorrow (30-40 words)",
  "thumbnail_prompt": "Detailed visual prompt for a bright, irresistible YouTube thumbnail illustration matching art style: {art_style}. No text in image.",
  "tags": ["10 relevant YouTube tags for kids stories, rhymes, and learning"],
  "segment_outlines": [
    {{
      "segment_type": "story | poem | learning",
      "title": "Unique charming title",
      "moral": "Short 4-8 word takeaway",
      "color_theme": "#HexColor (bright kid-friendly)",
      "premise": "2-sentence summary of what happens"
    }}
  ]
}}
"""
    outline_resp = client.models.generate_content(
        model=text_model,
        contents=outline_prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.9,
        ),
    )
    outline = _extract_json(outline_resp.text or "{}")
    segment_outlines = outline.get("segment_outlines", [])

    # Step 2: Expand each segment into rich, scene-by-scene narration + image prompts
    full_segments: list[dict[str, Any]] = []
    for idx, bp in enumerate(blueprint):
        seg_meta = (
            segment_outlines[idx]
            if idx < len(segment_outlines)
            else {
                "segment_type": bp["type"],
                "title": f"Wonderful Adventure {idx + 1}",
                "moral": "Kindness and curiosity brighten every day",
                "color_theme": "#FF8C42",
                "premise": "A cheerful kid-friendly adventure.",
            }
        )
        seg_title = seg_meta.get("title", f"Segment {idx + 1}")
        seg_type = bp["type"]
        target_words = bp["target_words"]
        num_scenes = bp["scenes"]

        if log:
            log(
                f"Writing {seg_type} {idx + 1}/{len(blueprint)}: '{seg_title}' "
                f"(~{target_words} words, {num_scenes} scenes)..."
            )

        style_guidance = {
            "story": "Write an engaging, heartwarming children's moral story with lovable characters, gentle dialogue, vivid sensory details, a fun mini-challenge, and a happy resolution.",
            "poem": "Write a bouncy, musical, rhythmic children's poem/nursery rhyme with clear rhyming couplets (AABB or ABCB) that sounds delightful when read aloud slowly to young children.",
            "learning": "Write an interactive, cheerful early-learning mini-lesson (e.g., counting, colors, shapes, animals, good habits, weather, or manners) that asks kids fun gentle questions and celebrates their answers.",
        }[seg_type]

        seg_prompt = f"""
Write the complete script for segment "{seg_title}" (type: {seg_type}) for kids aged {age_group}.
Premise: {seg_meta.get("premise", "")}
Moral/Takeaway: {seg_meta.get("moral", "")}
Style instructions: {style_guidance}

Requirements:
- Split the segment into EXACTLY {num_scenes} scenes.
- Total narration across all {num_scenes} scenes MUST be approximately {target_words} words (about {max(35, target_words // num_scenes)} words per scene).
- Use warm, simple, joyful spoken English suitable for Text-to-Speech narration (no stage directions like [laughs] or *smiles*, no markdown, only natural spoken words and punctuation).
- For each scene, include 2D cartoon choreography fields:
  - `setting`: one of `"meadow"`, `"forest"`, `"rainbow_garden"`, `"playroom"`, `"starry_night"`
  - `characters`: array of 1 to 3 cute animal characters from `["bear", "bunny", "squirrel", "duck", "fox", "owl"]`
  - `prop`: one of `"acorn"`, `"apple"`, `"heart"`, `"music_notes"`, `"sparkles"`
  - `highlight_text`: short 2-4 word playful toddler popup banner (e.g. `"SHARING IS CARING!"`, `"A IS FOR APPLE"`, `"COUNT 1 2 3!"`)
  - `image_prompt`: rich visual illustration prompt in style "{art_style}" (no text in image).

Return ONLY valid JSON:
{{
  "scenes": [
    {{
      "narration": "Spoken narration for this scene...",
      "setting": "meadow",
      "characters": ["bear", "bunny"],
      "prop": "heart",
      "highlight_text": "SHARING IS CARING!",
      "image_prompt": "Detailed visual illustration prompt..."
    }}
  ]
}}
"""
        seg_resp = client.models.generate_content(
            model=text_model,
            contents=seg_prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.85,
            ),
        )
        seg_data = _extract_json(seg_resp.text or "{}")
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
