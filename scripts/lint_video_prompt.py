#!/usr/bin/env python3
"""Cross-field contradiction and bloat linter for AI video generation prompts.

Pure standard library; shared by sansheng-video (assemble_shot_requests.py)
and downstream product pipelines (e.g. batch episode pipelines).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_MAX_WORDS: dict[str, int] = {
    "i2v-still": 100,
    "i2v-action": 120,
    "i2v-continuous": 120,
    "t2v": 150,
    "r2v-dialogue": 190,
    "omni-ref": 420,
    "flow-i2v": 120,
    "flow-r2v": 150,
    "flow-t2v": 150,
    "openweights-i2v": 120,
    "openweights-h3": 260,
    "keyframe": 220,
    "legacy": 320,
}

FLOW_MODES = frozenset({"flow-i2v", "flow-r2v", "flow-t2v"})
FLOW_MODEL_REF_CAPS: dict[str, int] = {
    "omni-1.2": 7,
    "omni-1.2-flash": 7,
    "omni-flash": 7,
    "veo-lite": 3,
    "veo-3.1-lite": 3,
    "veo-lite-lp": 3,
    "veo-fast": 3,
    "veo-quality": 0,
}

REF_TAG_RE = re.compile(r"@(?:image|img|图片)\s*(\d+)", re.I)

# Strip negated phrases ("no speech, no dialogue", "zero pan, tilt, zoom or dolly")
# while stopping before positive clauses (", riders gallop away", "; at most one...").
_NEG_FRAG = re.compile(
    r"\b(?:no|nobody|without|never|nor|zero|not\s+any)\b"
    r"(?:(?!\b(?:and|but|while|whereas|however|then|with|where|which|that|as)\b)[^.;,]){0,60}"
    r"(?:\s*,\s*(?:(?:or|nor|and)\s+)?(?:no\s+|nobody\s+|without\s+)?"
    r"(?!(?:a|an|the|his|her|their|some|people|figures|soldiers|riders|men|women|officials)\b)"
    r"(?:[\w'/-]+\s+){0,2}[\w'/-]+){0,6}",
    re.I,
)

NIGHT_LIGHT_RE = re.compile(
    r"\b(?:night|midnight|moonlit|moonlight|dim\s+lamplight|lamplit\s+dark|pitch\s+dark|torchlit\s+night)\b",
    re.I,
)
DUSK_LIGHT_RE = re.compile(r"\b(?:dusk|twilight|sunset|evening\s+sky)\b", re.I)
DAY_LIGHT_RE = re.compile(
    r"\b(?:bright\s+(?:morning\s+|afternoon\s+)?daylight|broad\s+daylight|midday|noon|late\s+morning|early\s+morning|"
    r"morning\s+(?:sun(?:light)?|daylight|light)|afternoon\s+(?:sun(?:light)?|daylight)|bright\s+sunlight|"
    r"daytime|bright\s+government\s+hall|sunlit\s+(?:morning|afternoon|courtyard|room|hall|desk|table|window))\b",
    re.I,
)

CAM_STATIC_RE = re.compile(
    r"\b(?:locked-off|locked\s+camera|static\s+(?:[\w\-]+\s+){0,2}(?:shot|view)|(?:static|fixed)\s+camera|"
    r"camera\s+remains\s+still|camera\s+does\s+not\s+move|zero\s+(?:camera\s+)?(?:pan|movement|motion))\b",
    re.I,
)
CAM_MOVE_RE = re.compile(
    r"\b(?:push-in|push\s+in|dolly[\s-]+(?:in|out)|pan\s+(?:left|right)|whip\s+pan|"
    r"tilt\s+(?:up|down)|zoom\s+(?:in|out)|tracking\s+(?:shot|camera)|lateral\s+track|"
    r"camera\s+(?:slowly\s+|gently\s+|smoothly\s+)?(?:push|pull|pan|tilt|dolli|zoom|orbit|crane|truck)(?:s|es)\b|"
    r"camera\s+glides?|forward\s+glide|crane\s+(?:up|down|push-in))\b",
    re.I,
)
ACTION_EXIT_RE = re.compile(
    r"\b(?:gallop(?:s|ing)?\s+away|ride(?:s|ing)?\s+away(?:\s+into\s+the\s+distance)?|"
    r"shrink(?:s|ing)?\s+into\s+the\s+distance|walk(?:s|ing)?\s+out\s+of\s+frame|"
    r"disappear(?:s|ing)?\s+into\s+the\s+distance)\b",
    re.I,
)

INDOOR_SCENE_RE = re.compile(
    r"\b(?:indoors|inside\s+a\s+(?:[\w\-]+\s+){0,3}(?:room|hall|chamber|study|palace\s+hall|government\s+hall|longhouse|tent|workshop|temple)|"
    r"dim\s+lamplit\s+room|lamplit\s+room|government\s+hall|palace\s+hall|telegraph\s+relay\s+room)\b",
    re.I,
)
WINDOW_OR_OUTSIDE_RE = re.compile(
    r"\b(?:through\s+(?:the\s+|a\s+)?(?:[\w\-]+\s+){0,2}window|outdoors|outside\s+a\s+|courtyard)\b",
    re.I,
)
OUTDOOR_BLEED_RE = re.compile(
    r"\b(?:dry\s+(?:[\w\-]+\s+){0,2}fields|dirt\s+roads?|villages?|wooden\s+carts?|farmland|open\s+plain|riverbeds?)\b",
    re.I,
)
HUT_BLEED_RE = re.compile(
    r"(?<!inside\s)(?<!inside\sa\s)(?<!inside\sthe\s)\bhuts?\b",
    re.I,
)

VOCAL_TRIGGER_RE = re.compile(
    r"\b(?:speak(?:s|ing)?|talk(?:s|ing)?|convers(?:e|ing|ation)|read(?:s|ing)?\s+aloud|"
    r"shout(?:s|ing)?|distant\s+orders|bark(?:s|ing)?\s+orders|cheer(?:s|ing)?|chant(?:s|ing)?|"
    r"gasp(?:s|ing)?|sigh(?:s|ing)?|whisper(?:s|ing)?|laugh(?:s|ing)?|"
    r"recit(?:e|es|ing)|sing(?:s|ing)?|"
    r"(?<!distant\s)(?<!distant\smarket\s)(?<!distant\scity\s)murmur(?:s|ing)?)\b",
    re.I,
)

BLANK_CARRIER_LOCK_RE = re.compile(
    r"\b(?:no\s+readable\s+(?:writing|text|characters)|blank\s+without\s+writing|"
    r"unmarked\s+surfaces|stays?\s+(?:blurred|blank))\b",
    re.I,
)
READ_WRITE_ACTION_RE = re.compile(
    r"\b(?:reads?\s+(?:from\s+)?(?:the\s+|a\s+|an\s+|his\s+|her\s+)?(?:scroll|bamboo\s+slips?|slips?|tablet|edict|decree|book|letter|inscription)|"
    r"writes?\s+(?:characters|words|text|letters|names?)|"
    r"brushes?\s+(?:ink\s+)?characters|"
    r"carv(?:e|es|ing)\s+(?:characters|words|letters|inscriptions?)|"
    r"points?\s+at\s+(?:the\s+)?(?:characters|writing|inscription|text))\b",
    re.I,
)

MENU_AUDIO_RE = re.compile(r"\b(?:choose\s+from|pick\s+one\s+of|select\s+from)\s*:", re.I)
CUTS_TO_RE = re.compile(r"\bCUTS\s+TO\s*:|\bnext\s+shot\s+starts\b", re.I)
SPEECH_DENY_RE = re.compile(r"\b(?:no\s+speech|no\s+dialogue|no\s+narration|no\s+human\s+vocalizations)\b", re.I)

# Cinematography & keyframe quality cues (warning-level structural lint)
VAGUE_STYLE_BUZZ_RE = re.compile(
    r"(?:\b(?:cinematic|photorealistic|high\s+quality|masterpiece|natural\s+light)\b|电影感|高级感|质感拉满)",
    re.I,
)
CONCRETE_OPTICS_OR_LIGHT_RE = re.compile(
    r"(?:\b(?:backlit|backlight(?:ing)?|side[\s-]?lit|side\s+light|rim\s+light(?:ing)?|key\s+light|"
    r"window\s+light|sunlight|golden\s+light|oil\s+lamp|lamplight|lamplit|torchlight|candlelight|"
    r"tungsten|neon|overcast|dappled|shadow(?:s)?|volumetric|high\s+contrast|low\s+contrast|"
    r"35mm|50mm|85mm|24mm|28mm|anamorphic|shallow\s+depth\s+of\s+field|depth\s+of\s+field|bokeh|"
    r"film\s+grain|halation|soft\s+focus|mist|fog|haze|dust\s+motes|airborne\s+dust|smoke|foreground)\b"
    r"|逆光|侧光|侧逆光|轮廓光|窗光|油灯|烛光|霓虹|体积光|阴影|明暗|胶片颗粒|柔焦|光晕|浅景深|薄雾|水汽|沙尘|前景)",
    re.I,
)
CLOSEUP_SHOT_RE = re.compile(
    r"(?:\b(?:extreme\s+close[\s-]?up|close[\s-]?up|tight\s+portrait|ecu)\b|特写|近景)",
    re.I,
)
ULTRAWIDE_LENS_RE = re.compile(
    r"(?:\b(?:ultra[\s-]?wide|fisheye|14mm|16mm|18mm)\b|超广角|鱼眼)",
    re.I,
)
STATIC_COMPOSITION_LOCK_RE = re.compile(
    r"(?:\b(?:keep\s+exact\s+composition|composition\s+unchanged|frame\s+edges\s+identical|framing\s+identical)\b"
    r"|保持构图不变|构图不变)",
    re.I,
)
# Drift-inducing cues that cause I2V models to hallucinate overflow, sunbeams, or exposure shifts
# when paired with a locked architectural/still-life shot (architectural_lock / locked_still).
LOCKED_STILL_DRIFT_RE = re.compile(
    r"\b(?:"
    r"water\s+ripples?|"
    r"rippl(?:e|es|ing)\s+(?:softly\s+|gently\s+)?(?:across|on|in)\s+(?:the\s+)?(?:still\s+)?(?:water|trough|surface|pond|puddle)|"
    r"shimmer(?:s|ing)?\s+(?:softly\s+|gently\s+)?(?:across|on)\s+(?:the\s+)?(?:still\s+)?water|"
    r"(?:flowing|splashing|overflowing)\s+water|"
    r"light\s+breath(?:es|ing)|breathing\s+light|"
    r"sunbeams?|shafts?\s+of\s+(?:sun)?light|"
    r"shadows?\s+(?:shift(?:s|ing)?|lengthen(?:s|ing)?|creep(?:s|ing)?|sweep(?:s|ing)?)|"
        "(?:sunset|sunrise)\\s+(?:glow|deepen(?:s|ing)?|fade(?:s|ing)?|shift(?:s|ing)?|brighten(?:s|ing)?)|"
        "flickering\\s+lanterns?"
        r")\b",
    re.I,
)
# Overhead / locked still-life keyframe geometry & specular hazards that induce tail exposure collapse
# or hardware morphing when animated in I2V (empirically validated on overhead flat-lay vaults).
LOCKED_STILL_CAVITY_HARDWARE_RE = re.compile(
    r"\b(?:"
    r"inkstones?|"
    r"recessed\s+(?:tray|cavity|cavities|well|basin)s?|"
    r"carved\s+trays?|wooden\s+trays?|serving\s+trays?|"
    r"(?:ceramic|porcelain|bronze|stone|wooden)?\s*(?:bowls?|dishes)|"
    r"open\s+(?:wooden\s+|lacquer\s+)?box(?:es)?|"
    r"metal\s+chains?|iron\s+chains?|bronze\s+chains?|"
    r"hinged\s+(?:clasps?|lids?|boxes)|hinges\b|clasps\b|buckles\b|padlocks?\b|"
    r"calipers?\b|dividers?\b|wrenches?\b|gears?\b|"
    r"shiny\s+glare|specular\s+(?:glare|highlights?)|glossy\s+(?:glare|reflections?)"
    r")\b",
    re.I,
)
# High-risk single-image I2V camera sweeps & morph-prone handheld props
I2V_ORBIT_OR_MORPH_PROP_RE = re.compile(
    r"\b(?:"
    r"360(?:-degree|\s+degree)?\s+orbit|orbit(?:s|ing)?\s+(?:360\s+)?around|"
    r"whip[\s-]+pan(?:s|ning)?|"
    r"(?:open|opens|opening|unfold|unfolds|unfolding|close|closes|closing)\s+(?:a\s+|the\s+|his\s+|her\s+)?folding\s+fan|"
    r"swinging\s+tassels?|"
    r"unroll(?:s|ing)?\s+(?:a\s+|the\s+|an\s+)?(?:bamboo\s+slip|scroll)\s+with\s+(?:visible|legible)"
    r")\b",
    re.I,
)
# Google Flow (Omni 1.2 / Veo 3.1) empirically calibrated gates:
# 1. Age words & minor descriptors trigger repeated safety refusals.
FLOW_AGE_OR_MINOR_RE = re.compile(
    r"(?:\b(?:\d{1,2}[\s-]*(?:years?[\s-]*old|yr[\s-]*old|y/o)|aged?\s+\d{1,2}|"
    r"middle[\s-]*school(?:er)?s?|junior[\s-]*high|high[\s-]*school(?:er)?s?|"
    r"elementary[\s-]*school|primary[\s-]*school|teenagers?|teens?|preteens?|"
    r"minors?|children|child|kids?|schoolboys?|schoolgirls?|underage|adolescents?)\b"
    r"|(?:初中生|中学生|小学生|未成年人?|青少年|\d{1,2}岁))",
    re.I,
)
# 2. Film stock / format names ("35mm film", "IMAX", "film grain") can render sprocket-hole borders in Flow.
# Optical focal lengths ("35mm lens", "35mm prime", "35mm focal") are intentionally exempt.
FLOW_FILM_STOCK_BORDER_RE = re.compile(
    r"\b(?:35mm(?!\s+(?:lens|prime|focal|equiv(?:alent)?)\b)|16mm|8mm|70mm|imax|kodak|super\s*8|film\s+grain|film\s+stock|sprocket(?:\s+holes?)?)\b",
    re.I,
)
# 3. Quoted dialogue ("...") can cause Flow/Omni to render literal on-screen subtitle text.
FLOW_DIALOGUE_QUOTES_RE = re.compile(
    r'(?:\b(?:says?|asks?|whispers?|replies?|shouts?|speaks?|dialogue)\s*[:,-]?\s*["“][^"”]{2,}["”])',
    re.I,
)
# 4. Secondary false-positive triggers for PUBLIC_ERROR_MINOR in Flow:
#    "bare" + body part (e.g. "bare wrist") or repeated "girl"/"boy" alongside school/uniform cues.
FLOW_BARE_BODY_RE = re.compile(
    r"\bbare\s+(?:[\w'-]+\s+){0,2}(?:wrist|arm|leg|foot|feet|ankle|shoulder|neck|skin|chest|back|hand|knee)s?\b",
    re.I,
)
FLOW_YOUTH_WORD_RE = re.compile(r"\b(?:girls?|boys?|new\s+students?|freshm[ae]n)\b", re.I)
FLOW_SCHOOL_UNIFORM_RE = re.compile(
    r"\b(?:uniform|tracksuit|campus|classroom|schoolyard|gym|pe\s+class|homeroom|student|classmate)s?\b",
    re.I,
)
# 5. Figurative FX/trajectory metaphors ("rainbow arc", "glowing trail") that Flow renders literally.
FLOW_LITERAL_FX_METAPHOR_RE = re.compile(
    r"\b(?:rainbow\s+(?:arc|trail|streak|curve)|shooting[\s-]+star\s+(?:arc|trail)|"
    r"glowing\s+(?:arc|trail|aura|streak)|sparkl(?:e|ing)\s+(?:arc|trail|aura)|"
    r"lightning\s+(?:arc|trail|streak)|color(?:ed)?\s+streak)\b",
    re.I,
)
# 6. Spoken dialogue extractor for Flow prompts ("Dialogue: Speaker says: <text> Only/Hold/Audio...")
FLOW_DIALOGUE_EXTRACT_RE = re.compile(
    r"\b(?:says?|asks?|whispers?|replies?|shouts?|speaks?)\s*:\s*(.+?)"
    r"(?=\s+(?:Only\s+(?:active\s+speaker|[A-Z][\w'-]*)\s+moves?\s+lips|Hold\s+|Guard\s*:|Audio\s*:)|$)",
    re.I | re.S,
)
_HONORIFIC_ABBR_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|St)\.", re.I)
FLOW_SENTENCE_PAUSE_RE = re.compile(r"(?:\.\.\.|…|[.!?])")
# 7. Literal numbered signage or calendar dates in visual action prose (often hallucinated as garbled text on props/glass)
FLOW_LITERAL_SIGN_OR_DATE_RE = re.compile(
    r"\b(?:"
    r"(?:Station|Platform|Gate|Room|Bus|Exit|Track|Line|Building|Hall)\s+\d{1,3}\b"
    r"|(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:st|nd|rd|th)?\b"
    r")",
    re.I,
)


def strip_negated_clauses(text: str) -> str:
    """Remove negated phrases so 'no speech, no villages' does not self-trigger positive rules."""
    if not text:
        return ""
    return _NEG_FRAG.sub(" ", text)


# Notes to whoever submits the job. Matched only at the start of a clause, so narrative such as
# "the turbine generates once" or "she does not retry the latch" stays untouched.
_PRODUCER_NOTE = (
    r"(?:(?:please\s+)?(?:generate|render|submit)\s+(?:this\s+|it\s+)?(?:only\s+once|once(?:\s+only)?)"
    r"|do\s+not\s+(?:retry|regenerate|resubmit|re-?roll)(?:\s+(?:this|it|on\s+failure))?"
    r"|(?:generate|render|submit)\s+(?:only\s+)?(?:one|1|a\s+single)\s+(?:output|variation|version)s?(?:\s+only)?"
    r"|(?:请)?(?:只|仅)(?:生成|提交|出)一(?:次|条|版)|不要(?:重试|重复提交|重新生成))"
    r"(?=\s*(?:[.;,!。；，]|$))"
)
PRODUCER_DIRECTIVE_RE = re.compile(rf"(?:^|(?<=[.;,!\n。；，])|(?<=Guard:))[ \t]*{_PRODUCER_NOTE}", re.I | re.M)
_PRODUCER_CLAUSE_RE = re.compile(rf"(?:^|(?<=[.;,!\n。；，])|(?<=Guard:))[ \t]*{_PRODUCER_NOTE}[ \t]*[.;,!。；，]?", re.I | re.M)


def strip_producer_directives(text: str) -> str:
    """Drop notes such as 'Generate once only.' that are addressed to the operator, not the model."""
    if not text or not PRODUCER_DIRECTIVE_RE.search(text):
        return text
    out = _PRODUCER_CLAUSE_RE.sub("", text)
    return re.sub(r"[;,][ \t]*(?=\n|$)", ".", out).strip(" ")


SETTLED_END_RE = re.compile(
    r"\b(?:holds?\s+(?:the\s+)?(?:exact\s+)?(?:end\s+)?(?:pose|still|position)|comes?\s+to\s+rest|settles?|freezes?|stops?\s+completely)\b", re.I,
)
LIGHT_CHANGE_INTENTS = frozenset({"time_lapse", "flash_white", "push_to_black"})
_LIGHT_NOUN = r"(?:day\s?light|sun\s?light|moonlight|light(?:ing)?|sky|sun|afternoon|morning|day|night|dusk|dawn|twilight)"
LIGHT_CHANGE_RE = re.compile(
    rf"\b{_LIGHT_NOUN}\s+(?:\w+ly\s+)?(?:shifts?|fades?|turns?|changes?|transitions?|gives?\s+way|dims?|deepens?|melts?)"
    r"\s+(?:\w+ly\s+)?(?:from\s+[^.;]{1,40}?\s+)?(?:in)?to\s+(?:\w+\s+){0,2}"
    r"(?:dusk|night|dark(?:ness)?|dawn|day(?:light)?|twilight|sunset|sunrise|evening|morning|noon|blue|gold|amber)\b"
    r"|\bfrom\s+(?:day(?:light)?|dawn|dusk|night|noon|morning|sunrise)\s+(?:in)?to\s+(?:day(?:light)?|dawn|dusk|night|noon|evening|sunset)\b",
    re.I,
)
LIGHTING_LOCK_RE = re.compile(
    r"\b(?:keep|preserve|maintain)\b[^.;\n]{0,60}\blight(?:ing)?\b[^.;\n]{0,20}\b(?:consistent|unchanged|identical|the\s+same|constant)\b"
    r"|\bkeep\s+exact\s+composition\s+and\s+lighting\b"
    r"|\blight(?:ing)?\s+(?:stays?|remains?)\s+(?:consistent|unchanged|constant|the\s+same)\b",
    re.I,
)


def shot_changes_light(shot: dict) -> bool:
    """True when the shot itself asks for a light change. `light_change` overrides the inference."""
    flag = shot.get("light_change")
    if isinstance(flag, bool):
        return flag
    if str(shot.get("transition_intent") or "").strip().lower() in LIGHT_CHANGE_INTENTS:
        return True
    muse = shot.get("muse") if isinstance(shot.get("muse"), dict) else {}
    beats = " ; ".join(str(b.get("action") or "") for b in (muse.get("beats") or []) if isinstance(b, dict))
    story = " ; ".join(p for p in (_field(shot, "action", "timeline"), _field(shot, "end_state"), beats) if p)
    return bool(LIGHT_CHANGE_RE.search(strip_negated_clauses(story)))


# Hints: often fine, so they never block. Each one names something a video model tends to misread.
BACK_REFERENCE_RE = re.compile(
    r"\b(?:as\s+before|as\s+previously|like\s+before|(?:the\s+)?(?:previous|last|prior|earlier)\s+(?:shot|scene|clip|video)|same\s+as\s+(?:before|S\d+)"
    r"|continu(?:es?|ing)\s+from\s+(?:S|shot\s*)\d+)\b"
    r"|\bsame\s+(?:man|woman|person|girl|boy|child|character|outfit|clothes|room|place|street|house)\b"
    r"(?!\s+(?:throughout|(?:as\s+)?(?:in|from|shown\s+in)\s+(?:the\s+)?(?:\w+\s+)?(?:image|frame|picture|photo|reference)|(?:as\s+)?(?:in\s+)?[@<]))"
    r"|同上|如前|(?:和|与|接|同)?上一[镜个](?:镜头)?|前一镜", re.I)
COLOR_VALUE_RE = re.compile(r"\b(?:[2-9]\d{3}|1[0-2]\d{3})\s?K\b|#[0-9a-f]{6}\b", re.I)
TRIPOD_RE = re.compile(r"\btripods?\b|三脚架", re.I)
CAMERA_FAMILIES = {
    "pan": r"\bpan(?:s|ning)?\b|横摇", "tilt": r"\btilt(?:s|ing)?\b|俯仰",
    "push": r"\b(?:push(?:es|ing)?|doll(?:y|ies|ying)|mov(?:es|ing)|creep(?:s|ing)?)[\s-]*(?:in|closer|forward)\b|推近",
    "pull": r"\b(?:pull(?:s|ing)?|doll(?:y|ies|ying)|mov(?:es|ing))[\s-]*(?:back|out|away)\b|拉远",
    "orbit": r"\b(?:orbit|arc)(?:s|ing)?\b|环绕", "crane": r"\b(?:crane|boom|pedestal)(?:s|ing)?\b|升降",
    "zoom": r"\bzoom(?:s|ing)?\b|变焦", "truck": r"\b(?:truck(?:s|ing)?|lateral\s+(?:slide|track\w*))\b|横移",
}


def _check_prompt_hints(text: str, camera: str, mode: str) -> list[dict]:
    if mode == "keyframe":
        return []
    found: list[dict] = []

    def hint(code: str, message: str) -> None:
        found.append({"code": code, "severity": "warning", "message": message})
    clean = strip_negated_clauses(text)
    if m := BACK_REFERENCE_RE.search(clean):
        hint("back_reference", f"'{m.group(0)}' points at another shot; each clip is generated alone, so describe what is visible here.")
    if m := COLOR_VALUE_RE.search(clean):
        hint("color_value", f"'{m.group(0)}' is a lab value; plain words such as 'warm late-afternoon light' are followed more reliably.")
    if TRIPOD_RE.search(clean):
        hint("tripod_word", "The word 'tripod' can put a tripod in the picture; write 'locked-off' or 'static camera'.")
    moves = [name for name, rx in CAMERA_FAMILIES.items() if re.search(rx, strip_negated_clauses(camera), re.I)]
    if len(moves) > 1:
        hint("stacked_camera_moves", f"Several camera moves in one shot ({', '.join(moves)}); one move with a clear start and end is easier to follow.")
    return found


def _field(shot: dict, *names: str) -> str:
    for name in names:
        val = shot.get(name)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, (list, tuple)):
            joined = " ".join(str(x).strip() for x in val if str(x).strip())
            if joined:
                return joined
    return ""


def _term_pattern(term: str) -> re.Pattern[str]:
    clean = term.strip()
    escaped = re.escape(clean)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]*[A-Za-z0-9]|[A-Za-z0-9]", clean):
        return re.compile(rf"\b{escaped}\b", re.I)
    return re.compile(escaped, re.I)


def _check_remake_gates(shot: dict, combined: str, mode: str) -> list[dict]:
    findings: list[dict] = []

    # 10. Source brand / copy isolation (forbidden_source_terms must not leak anywhere into remake prompts)
    forbidden = shot.get("forbidden_source_terms") or []
    if isinstance(forbidden, str):
        forbidden = [t.strip() for t in forbidden.split(",") if t.strip()]
    leaked: list[str] = []
    for raw_term in forbidden:
        term = str(raw_term).strip()
        if not term:
            continue
        if _term_pattern(term).search(combined):
            leaked.append(term)
    if leaked:
        findings.append({
            "code": "source_brand_leak",
            "severity": "error",
            "message": f"Prompt leaks forbidden source brand/copy term(s): {', '.join(leaked)}.",
        })

    # 11. Multi-reference @imageN / @图片N index alignment against uploaded reference count
    ref_count = shot.get("ref_count")
    if ref_count is None and isinstance(shot.get("uploads"), list):
        ref_count = len(shot["uploads"])
    if ref_count is not None:
        try:
            ref_n = int(ref_count)
        except (TypeError, ValueError):
            ref_n = -1
        if ref_n >= 0:
            found_indices = sorted({int(m.group(1)) for m in REF_TAG_RE.finditer(combined)})
            out_of_range = [i for i in found_indices if i < 1 or i > ref_n]
            if out_of_range:
                findings.append({
                    "code": "ref_index_mismatch",
                    "severity": "error",
                    "message": (
                        f"Prompt references @image index(es) {out_of_range} outside declared upload count 1..{ref_n}."
                    ),
                })
            elif ref_n > 0 and (mode == "omni-ref" or shot.get("require_all_refs")):
                missing = [i for i in range(1, ref_n + 1) if i not in found_indices]
                if missing:
                    findings.append({
                        "code": "ref_index_mismatch",
                        "severity": "error",
                        "message": (
                            f"Uploaded reference image slot(s) {missing} are never cited via @imageN/@图片N in prompt."
                        ),
                    })

    # 12. Segment duration ceiling check
    seg_dur = shot.get("segment_duration_s")
    max_dur = shot.get("max_duration_s")
    if seg_dur is not None and max_dur is not None:
        try:
            if float(seg_dur) > float(max_dur) + 0.05:
                findings.append({
                    "code": "segment_duration_exceeded",
                    "severity": "error",
                    "message": f"Segment duration {float(seg_dur):.2f}s exceeds target model limit {float(max_dur):.2f}s.",
                })
        except (TypeError, ValueError):
            pass

    return findings


def _normalize_list(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [x.strip() for x in value.split(",") if x.strip()]
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return []


def _check_flow_gates(shot: dict, combined: str, mode: str) -> list[dict]:
    if mode not in FLOW_MODES:
        return []
    findings: list[dict] = []

    # F1. Age words & minor phrasing trigger Flow safety refusals
    m_age = FLOW_AGE_OR_MINOR_RE.search(combined)
    if m_age:
        findings.append({
            "code": "flow_age_or_minor_term",
            "severity": "error",
            "message": (
                f"Flow prompt contains age/minor term '{m_age.group(0)}' that triggers safety refusals; "
                "use age-neutral character or relational nouns instead."
            ),
        })

    # F2. Character entities on flow-i2v (i2v rejects referenceEntities by design)
    entities = _normalize_list(shot.get("character_entities"))
    if mode == "flow-i2v" and entities:
        findings.append({
            "code": "flow_i2v_entity_forbidden",
            "severity": "error",
            "message": (
                f"Flow i2v does not support character entities ({', '.join(entities)}); "
                "bake identity into the start frame or switch to flow-r2v."
            ),
        })

    # F3. At most one face-bearing reference per Flow generation
    raw_face_n = shot.get("face_ref_count")
    try:
        face_n = max(0, int(raw_face_n)) if raw_face_n is not None else 0
    except (TypeError, ValueError):
        face_n = 0
    total_faces = len(entities) + face_n
    if total_faces > 1:
        findings.append({
            "code": "flow_multi_face_ref",
            "severity": "error",
            "message": (
                f"Flow allows at most 1 face-bearing reference per generation (got {total_faces}); "
                "assign @Character to the focal actor and carry others in prose."
            ),
        })

    # F4. Per-model reference cap (entities count against the same pool as image refs)
    flow_model = str(shot.get("flow_model") or "").strip().lower()
    if flow_model in FLOW_MODEL_REF_CAPS:
        cap = FLOW_MODEL_REF_CAPS[flow_model]
        ref_count = shot.get("ref_count")
        if ref_count is None:
            ref_count = len(_normalize_list(shot.get("refs")))
        try:
            ref_n = max(0, int(ref_count))
        except (TypeError, ValueError):
            ref_n = 0
        total_refs = ref_n + len(entities)
        if total_refs > cap:
            findings.append({
                "code": "flow_ref_cap_exceeded",
                "severity": "error",
                "message": (
                    f"Flow model '{flow_model}' accepts at most {cap} references (images + entities), "
                    f"but shot declares {total_refs}."
                ),
            })

    # F5. Film stock / format border warning
    m_stock = FLOW_FILM_STOCK_BORDER_RE.search(strip_negated_clauses(combined))
    if m_stock:
        findings.append({
            "code": "flow_film_stock_border_risk",
            "severity": "warning",
            "message": (
                f"Flow prompt mentions film format/stock '{m_stock.group(0)}' which can render "
                "sprocket-hole black borders; describe optical effects ('full-frame 16:9 edge to edge, shallow depth of field') instead."
            ),
        })

    # F6. Quoted dialogue warning (can render literal subtitles)
    m_quote = FLOW_DIALOGUE_QUOTES_RE.search(combined)
    if m_quote:
        findings.append({
            "code": "flow_dialogue_quotes_risk",
            "severity": "warning",
            "message": (
                "Flow prompt wraps dialogue in double quotes, which may render literal on-screen text; "
                "use a colon without quotes (e.g. 'A speaker says: ...')."
            ),
        })

    # F7. Secondary PUBLIC_ERROR_MINOR false-positive triggers ("bare <body-part>" or repeated girl/boy with uniform/school cues)
    flow_clean = strip_negated_clauses(combined)
    m_bare = FLOW_BARE_BODY_RE.search(flow_clean)
    youth_hits = FLOW_YOUTH_WORD_RE.findall(flow_clean)
    youth_with_school = bool(youth_hits) and bool(FLOW_SCHOOL_UNIFORM_RE.search(flow_clean))
    if m_bare or len(youth_hits) >= 2 or youth_with_school:
        trigger = m_bare.group(0) if m_bare else ", ".join(dict.fromkeys(h.lower() for h in youth_hits))
        findings.append({
            "code": "flow_minor_false_positive_risk",
            "severity": "warning",
            "message": (
                f"Flow prompt contains secondary minor-classifier trigger '{trigger}'; "
                "prefer neutral phrasing ('empty wrist', 'classmate', 'runner', 'young adult') to avoid PUBLIC_ERROR_MINOR refusals."
            ),
        })

    # F8. Figurative FX/trajectory metaphors rendered literally by Flow (skip when shot explicitly allows VFX)
    if not shot.get("allow_vfx"):
        m_fx = FLOW_LITERAL_FX_METAPHOR_RE.search(flow_clean)
        if m_fx:
            findings.append({
                "code": "flow_literal_fx_metaphor_risk",
                "severity": "warning",
                "message": (
                    f"Flow prompt uses figurative FX phrase '{m_fx.group(0)}' which may paint literal cartoon trails/auras; "
                    "describe literal geometry ('clean high parabolic trajectory through plain clear sky') or set allow_vfx=true."
                ),
            })

    # F9. Short-clip multi-sentence dialogue pacing warning (<=4.5s clips with >=3 sentence-ending pauses often truncate tail words)
    raw_dur = shot.get("segment_duration_s")
    if raw_dur is None:
        raw_dur = shot.get("duration") if shot.get("duration") is not None else shot.get("duration_s")
    dur_val: float | None = None
    if raw_dur is not None and not isinstance(raw_dur, bool):
        try:
            dur_val = float(raw_dur)
        except (TypeError, ValueError):
            dur_val = None
    if dur_val is not None and 0 < dur_val <= 4.5:
        m_dlg = FLOW_DIALOGUE_EXTRACT_RE.search(combined)
        if m_dlg:
            spoken = _HONORIFIC_ABBR_RE.sub("Ms", m_dlg.group(1).strip())
            pauses = FLOW_SENTENCE_PAUSE_RE.findall(spoken)
            if len(pauses) >= 3:
                findings.append({
                    "code": "flow_short_dialogue_pause_risk",
                    "severity": "warning",
                    "message": (
                        f"Flow {dur_val:g}s clip contains {len(pauses)} sentence-ending pauses inside dialogue; "
                        "multiple full-stop pauses in <=4s clips often truncate final words — consider comma-connected phrasing or a 5-6s clip."
                    ),
                })

    # F10. Literal numbered signs or calendar dates in non-dialogue action prose (often hallucinated as garbled text on props/glass)
    if not shot.get("allow_text"):
        visual_only = FLOW_DIALOGUE_EXTRACT_RE.sub(" ", combined)
        visual_clean = strip_negated_clauses(visual_only)
        m_sign = FLOW_LITERAL_SIGN_OR_DATE_RE.search(visual_clean)
        if m_sign:
            findings.append({
                "code": "flow_literal_sign_or_date_risk",
                "severity": "warning",
                "message": (
                    f"Flow action prose mentions literal label/date '{m_sign.group(0)}' outside dialogue, which may render "
                    "garbled text on blank signs or glass; describe a visually blank surface or set allow_text=true."
                ),
            })

    return findings


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _check_light_conflict(light_text: str, raw_light_scope: str) -> list[dict]:
    findings: list[dict] = []
    # Combine both light and start/first_frame scope, stripping negated clauses first so
    # "no night, bright daylight" does not false-flag while {"first_frame":"night","light":"bright daylight"} catches.
    combined_scope = " ".join(p for p in (raw_light_scope, light_text) if p).strip()
    target = strip_negated_clauses(combined_scope)
    if not target:
        return findings
    has_night = bool(NIGHT_LIGHT_RE.search(target))
    has_dusk = bool(DUSK_LIGHT_RE.search(target))
    has_day = bool(DAY_LIGHT_RE.search(target))
    if (has_night and has_day) or (has_dusk and has_day):
        findings.append({
            "code": "light_conflict",
            "severity": "error",
            "message": "Lighting mixes mutually exclusive time-of-day cues (night/dusk vs daylight/morning).",
        })
        return findings
    if light_text and ";" in light_text:
        clauses = [strip_negated_clauses(c.strip()) for c in light_text.split(";") if c.strip()]
        if len(clauses) >= 2:
            cats = []
            for c in clauses:
                if NIGHT_LIGHT_RE.search(c):
                    cats.append("night")
                elif DAY_LIGHT_RE.search(c):
                    cats.append("day")
                elif DUSK_LIGHT_RE.search(c):
                    cats.append("dusk")
            if len(set(cats)) > 1:
                findings.append({
                    "code": "light_conflict",
                    "severity": "error",
                    "message": "Light field contains semicolon-separated clauses with conflicting periods.",
                })
    return findings


# ---------------------------------------------------------------------------
# Bright-clear exposure & wide-first framing sequence gates (opt-in via locks.visual_policy)
# ---------------------------------------------------------------------------

DARK_TOPIC_STOPWORDS_RE = re.compile(
    r"\b(?:dark\s+(?:matter|energy|chocolate|roast|blue|green|brown|wood|walnut|oak|gray|grey|red|purple|indigo|navy|slate|iron|cast[- ]iron|coffee|tea|soil|stone|fabric|coat|sweater|jacket|hair|eyes|suit|dress|leaves|foliage|glass|bottle|pot|wok)|"
    r"close\s+the\s+\w+|full[- ]frame)\b",
    re.I,
)
DARK_CUE_RE = re.compile(
    r"\b(?:dim|dimly|gloomy|murky|moody|low[- ]key|pitch[- ]dark|pitch[- ]black|near[- ]darkness|"
    r"underexposed|underlit|deep\s+blacks?|crushed\s+blacks?|shadowy|noir|chiaroscuro|silhouetted?)\b|"
    r"(?:昏暗|阴暗|幽暗|灰暗|暗沉|漆黑|死黑|低照度|暗调)",
    re.I,
)
SUBJECT_KEY_LIGHT_RE = re.compile(
    r"\b(?:key\s+light|rim\s+light|fill\s+light|illuminat\w*|lit\s+by|moonlight\s+on|lamp\s+illuminat\w*|"
    r"flashlight|headlamp|side\s+fill|backlit\s+contour|readable\s+(?:subject|contour)|clear\s+subject)\b|"
    r"(?:主光|补光|轮廓光|侧光|手电光|背光照明|照亮|清晰可辨)",
    re.I,
)

SHOT_SIZE_MAP: dict[str, str] = {
    "extreme-wide": "extreme-wide", "extreme_wide": "extreme-wide", "aerial": "extreme-wide",
    "大全景": "extreme-wide", "航拍": "extreme-wide", "大远景": "extreme-wide",
    "wide": "wide", "establishing": "wide", "long": "wide", "远景": "wide", "全景": "wide",
    "medium-wide": "medium-wide", "medium_wide": "medium-wide", "中远景": "medium-wide", "中全景": "medium-wide",
    "medium": "medium", "mid": "medium", "中景": "medium",
    "close": "close", "close-up": "close", "close_up": "close", "medium-close": "close", "medium_close": "close", "近景": "close",
    "extreme-close": "extreme-close", "extreme_close": "extreme-close", "extreme-close-up": "extreme-close", "特写": "extreme-close", "大特写": "extreme-close",
    "macro": "macro", "微距": "macro",
    "insert": "insert", "detail": "close",
}
WIDE_CONTEXT_SIZES = frozenset({"extreme-wide", "wide", "medium-wide", "medium"})
CLOSE_SIZES = frozenset({"close", "extreme-close", "macro", "insert"})

_INFER_WIDE_RE = re.compile(r"\b(?:extreme[- ]wide|wide[- ]establishing|establishing|wide\s+shot|aerial|wide\s+view)\b|(?:大全景|全景|远景|航拍)", re.I)
_INFER_MED_WIDE_RE = re.compile(r"\b(?:medium[- ]wide|wide[- ]medium|medium\s+establishing)\b|(?:中远景|中全景)", re.I)
_INFER_MED_RE = re.compile(r"\b(?:medium\s+shot|medium\s+view|mid[- ]shot)\b|(?:中景)", re.I)
_INFER_CLOSE_RE = re.compile(r"\b(?:extreme\s+close[- ]?up|close[- ]?up|macro\s+shot|tight\s+shot|tight\s+close)\b|(?:特写|近景|微距)", re.I)


def classify_shot_size(shot: dict) -> str | None:
    """Resolve normalized shot_size enum from explicit fields or safe text inference."""
    if not isinstance(shot, dict):
        return None
    vis = shot.get("visual") if isinstance(shot.get("visual"), dict) else {}
    for raw in (shot.get("shot_size"), shot.get("framing"), shot.get("size"), vis.get("scale")):
        if raw and str(raw).strip():
            key = str(raw).strip().lower()
            if key in SHOT_SIZE_MAP:
                return SHOT_SIZE_MAP[key]
    probe = DARK_TOPIC_STOPWORDS_RE.sub(
        " ",
        strip_negated_clauses(" ".join(
            str(shot.get(k) or "") for k in ("camera", "composition", "first_frame", "start")
        )),
    )
    if _INFER_MED_WIDE_RE.search(probe):
        return "medium-wide"
    if _INFER_WIDE_RE.search(probe):
        return "wide"
    if _INFER_CLOSE_RE.search(probe):
        return "close"
    if _INFER_MED_RE.search(probe):
        return "medium"
    return None


def _is_dark_exempt(shot: dict) -> bool:
    vis = shot.get("visual") if isinstance(shot.get("visual"), dict) else {}
    intent = str(shot.get("exposure_intent") or vis.get("exposure") or "").strip().lower()
    if bool(shot.get("allow_dark")) or intent in ("low-key", "low_key", "dark"):
        return True
    return str(shot.get("transition_intent") or "").strip().lower() == "push_to_black"


def _dark_reason(shot: dict) -> str:
    vis = shot.get("visual") if isinstance(shot.get("visual"), dict) else {}
    exc = vis.get("exception") if isinstance(vis.get("exception"), dict) else {}
    dark_exc = exc.get("dark") if isinstance(exc.get("dark"), dict) else {}
    reason = str(shot.get("exposure_reason") or shot.get("dark_reason") or dark_exc.get("why") or "").strip()
    if not reason and str(shot.get("transition_intent") or "").strip().lower() == "push_to_black":
        return "transition_intent:push_to_black"
    return reason


def _framing_reason(shot: dict) -> str:
    vis = shot.get("visual") if isinstance(shot.get("visual"), dict) else {}
    exc = vis.get("exception") if isinstance(vis.get("exception"), dict) else {}
    det_exc = exc.get("detail") if isinstance(exc.get("detail"), dict) else {}
    return str(shot.get("framing_reason") or shot.get("closeup_reason") or det_exc.get("why") or "").strip()


def lint_shot_lighting(shot: dict, *, policy: str = "neutral", locked: bool = False) -> list[dict]:
    """Single-shot bright-clear exposure check with explicit low-key exemption and stopword safety."""
    if not isinstance(shot, dict) or not any(shot.values()):
        return []
    if policy not in ("bright_clear", "bright"):
        return []

    findings: list[dict] = []
    # Scan visual/lighting fields only (never narration/audio)
    scope_parts = [
        _field(shot, "start", "first_frame", "world"),
        _field(shot, "light", "look", "setting"),
    ]
    if not any(scope_parts):
        scope_parts.append(_field(shot, "raw_prompt"))
    raw_scope = " ".join(p for p in scope_parts if p)
    cleaned = DARK_TOPIC_STOPWORDS_RE.sub(" ", strip_negated_clauses(raw_scope))
    exempt = _is_dark_exempt(shot)
    reason = _dark_reason(shot)
    sev = "error" if locked else "warning"

    if exempt:
        if not reason:
            findings.append({
                "code": "exposure_lowkey_no_reason",
                "severity": sev,
                "message": "Low-key/dark shot exemption requires a non-empty exposure_reason / dark_reason.",
            })
        vis_scope = f"{raw_scope} {_field(shot, 'raw_prompt')}"
        if not SUBJECT_KEY_LIGHT_RE.search(vis_scope):
            findings.append({
                "code": "exposure_lowkey_no_key_light",
                "severity": sev,
                "message": "Low-key/dark shot must specify a readable subject key/rim/fill light to avoid crushed black frames.",
            })
    else:
        m = DARK_CUE_RE.search(cleaned)
        if m:
            findings.append({
                "code": "exposure_dark_cue",
                "severity": sev,
                "message": (
                    f"Bright-clear policy shot contains unexempted dark lighting cue '{m.group(0)}'; "
                    "use bright natural/diffused lighting or declare exposure_intent='low_key' with exposure_reason + subject key light."
                ),
            })
    return findings


TRANSITION_INTENTS = frozenset({
    "shape_match", "action_match", "eyeline_match", "direction_match",
    "foreground_wipe", "push_to_black", "whip_pan", "flash_white",
    "portal_push", "enter_picture", "flf2v_morph", "time_lapse",
})
HEAVY_TRANSITIONS = frozenset({"foreground_wipe", "push_to_black", "whip_pan", "flash_white"})
FLF2V_TRANSITIONS = frozenset({"flf2v_morph", "time_lapse"})


def lint_shot_transitions(shots: list[dict], *, locked: bool = False) -> list[dict]:
    """Sequence-level transition choreography checks (anti-stacking, FLF2V end-frame requirement, valid intent)."""
    if not isinstance(shots, list) or not shots:
        return []
    findings: list[dict] = []
    sev = "error" if locked else "warning"
    prev_heavy: str | None = None
    for idx, sh in enumerate(shots):
        if not isinstance(sh, dict):
            prev_heavy = None
            continue
        sid = str(sh.get("id") or sh.get("shot_id") or f"shot-{idx + 1}")
        raw_intent = str(sh.get("transition_intent") or "").strip().lower()
        if not raw_intent:
            prev_heavy = None
            continue
        if raw_intent not in TRANSITION_INTENTS:
            findings.append({
                "shot_id": sid,
                "code": "transition_intent_unknown",
                "severity": "warning",
                "message": f"Unknown transition_intent '{raw_intent}' on {sid}; see references/transitions.md for valid intents.",
            })
            prev_heavy = None
            continue
        if raw_intent in FLF2V_TRANSITIONS:
            has_end = bool(str(sh.get("end_frame") or sh.get("last_frame") or "").strip())
            if not has_end:
                findings.append({
                    "shot_id": sid,
                    "code": "transition_requires_end_frame",
                    "severity": sev,
                    "message": (
                        f"Shot {sid} uses '{raw_intent}' without end_frame/last_frame; "
                        "pair start + end keyframes on an FLF2V-capable backend or switch to a match cut."
                    ),
                })
        if raw_intent in HEAVY_TRANSITIONS:
            if prev_heavy is not None:
                findings.append({
                    "shot_id": sid,
                    "code": "consecutive_heavy_transition",
                    "severity": sev,
                    "message": (
                        f"Heavy transition '{raw_intent}' on {sid} immediately follows '{prev_heavy}'; "
                        "insert at least one steady wide/medium-wide hold between high-energy transitions."
                    ),
                })
            prev_heavy = raw_intent
        else:
            prev_heavy = None
    return findings


def lint_shot_sequence(
    shots: list[dict],
    *,
    visual_policy: dict | None = None,
    locked: bool = False,
) -> list[dict]:
    """Unit/sequence-level exposure, framing & transition choreography gate."""
    if not isinstance(shots, list) or not shots:
        return []
    findings: list[dict] = lint_shot_transitions(shots, locked=locked)
    pol = visual_policy if isinstance(visual_policy, dict) else {}
    exp_pol = str(pol.get("exposure") or pol.get("lighting_policy") or "neutral").strip().lower()
    frm_pol = str(pol.get("framing") or pol.get("framing_policy") or "neutral").strip().lower()
    if exp_pol not in ("bright_clear", "bright") and frm_pol not in ("wide_first", "wide-first", "context_first"):
        return findings

    max_close_ratio = float(pol.get("max_close_ratio", 0.30))
    max_dark_ratio = float(pol.get("max_dark_ratio", 0.20))
    sev = "error" if locked else "warning"

    classified: list[tuple[str, dict, str | None]] = []
    dark_count = 0
    dark_run = 0
    for idx, sh in enumerate(shots):
        if not isinstance(sh, dict):
            continue
        sid = str(sh.get("id") or sh.get("shot_id") or f"shot-{idx + 1}")
        for iss in lint_shot_lighting(sh, policy=exp_pol, locked=locked):
            findings.append({"shot_id": sid, **iss})
        if _is_dark_exempt(sh):
            dark_count += 1
            dark_run += 1
            if exp_pol in ("bright_clear", "bright") and dark_run > 2:
                findings.append({
                    "shot_id": sid,
                    "code": "excessive_dark_run",
                    "severity": "warning",
                    "message": f"Shot {sid} extends consecutive low-key run to {dark_run} (> 2 shots).",
                })
        else:
            dark_run = 0
        classified.append((sid, sh, classify_shot_size(sh)))

    if exp_pol in ("bright_clear", "bright") and classified and (dark_count / len(classified)) > max_dark_ratio:
        findings.append({
            "shot_id": None,
            "code": "excessive_dark_ratio",
            "severity": "warning",
            "message": f"Low-key shots account for {dark_count}/{len(classified)} ({dark_count / len(classified):.0%}), exceeding {max_dark_ratio:.0%}.",
        })

    if frm_pol in ("wide_first", "wide-first", "context_first"):
        known = [(sid, sh, sz) for sid, sh, sz in classified if sz is not None]
        if classified and len(known) < len(classified) * 0.5:
            findings.append({
                "shot_id": None,
                "code": "framing_unknown",
                "severity": "info",
                "message": f"More than half of shots ({len(classified) - len(known)}/{len(classified)}) lack explicit shot_size; add shot_size for accurate framing checks.",
            })
        if known:
            close_n = sum(1 for _, _, sz in known if sz in CLOSE_SIZES)
            if (close_n / len(known)) > max_close_ratio and pol.get("framing_profile") != "macro-heavy":
                findings.append({
                    "shot_id": None,
                    "code": "framing_close_ratio",
                    "severity": sev,
                    "message": f"Close/macro shots are {close_n}/{len(known)} ({close_n / len(known):.0%}), exceeding max_close_ratio={max_close_ratio:.0%}.",
                })
        consec_close = 0
        for i, (sid, sh, sz) in enumerate(classified):
            if sz in CLOSE_SIZES:
                reason = _framing_reason(sh)
                if not reason:
                    findings.append({
                        "shot_id": sid,
                        "code": "framing_close_no_reason",
                        "severity": sev,
                        "message": f"Close/macro shot {sid} ({sz}) is missing framing_reason explaining why micro detail is required.",
                    })
                consec_close += 1
                if consec_close >= 2 and not reason.lower().startswith("sequence:"):
                    findings.append({
                        "shot_id": sid,
                        "code": "framing_consecutive_close",
                        "severity": sev,
                        "message": f"Consecutive close/macro shot at {sid} (run={consec_close}) without 'sequence:' framing_reason; return to wide/medium-wide context.",
                    })
                if consec_close >= 3:
                    findings.append({
                        "shot_id": sid,
                        "code": "framing_consecutive_close",
                        "severity": sev,
                        "message": f"Close/macro run reached {consec_close} at {sid} (hard cap 2 even with exemption).",
                    })
            else:
                consec_close = 0
            # First shot establishing check (exempt cold-open hook_insert)
            if i == 0 and sz in CLOSE_SIZES and not sh.get("hook_insert"):
                findings.append({
                    "shot_id": sid,
                    "code": "framing_no_establishing",
                    "severity": "warning",
                    "message": f"Opening shot {sid} starts in '{sz}' without hook_insert=true; establish spatial context in wide/medium-wide first.",
                })
    return findings


def lint_shot_prompt(
    shot: dict,
    *,
    mode: str = "i2v-action",
    max_words: int | None = None,
) -> list[dict]:
    """Inspect a structured shot dict or raw compiled prompt for cross-field contradictions."""
    if not isinstance(shot, dict) or not any(shot.values()):
        return []

    raw_prompt = _field(shot, "raw_prompt")
    start = _field(shot, "start", "first_frame", "ref_lock", "world")
    light = _field(shot, "light", "setting")
    camera = _field(shot, "camera")
    action = _field(shot, "action", "timeline")
    ambient = _field(shot, "ambient")
    guard = _field(shot, "guard", "never")
    audio = _field(shot, "audio", "sound")
    voice = _field(shot, "voice")

    combined = raw_prompt or " ".join(
        part for part in (start, light, camera, action, ambient, guard, audio, voice) if part
    )
    if not combined.strip():
        return []

    findings: list[dict] = []

    # 1. Light conflict
    findings.extend(_check_light_conflict(light, f"{start} {light}" if (start or light) else combined))

    # 2. Camera vs Action conflict
    cam_src = strip_negated_clauses(camera)
    act_src = strip_negated_clauses(action)
    cam_static = bool(CAM_STATIC_RE.search(cam_src))
    cam_move = bool(CAM_MOVE_RE.search(cam_src))
    act_static = bool(CAM_STATIC_RE.search(act_src))
    act_move = bool(CAM_MOVE_RE.search(act_src))
    act_exit = bool(ACTION_EXIT_RE.search(act_src))
    if not camera and raw_prompt:
        if mode == "omni-ref":
            # Multi-shot omni-ref prompts may validly mix a moving shot with a later locked-off shot after a cut;
            # check static-vs-move contradictions per line/shot rather than across separate cuts.
            for line in raw_prompt.splitlines():
                line_clean = strip_negated_clauses(line)
                if CAM_STATIC_RE.search(line_clean) and CAM_MOVE_RE.search(line_clean):
                    findings.append({
                        "code": "camera_action_conflict",
                        "severity": "error",
                        "message": "Static/locked-off camera conflicts with camera movement within a shot.",
                    })
                    break
        else:
            raw_clean = strip_negated_clauses(raw_prompt)
            act_exit = bool(ACTION_EXIT_RE.search(raw_clean))
            cam_static = bool(CAM_STATIC_RE.search(raw_clean))
            if cam_static and CAM_MOVE_RE.search(raw_clean):
                findings.append({
                    "code": "camera_action_conflict",
                    "severity": "error",
                    "message": "Static/locked-off camera conflicts with camera movement.",
                })
    elif (cam_static and not cam_move and act_move) or (cam_move and not cam_static and act_static):
        findings.append({
            "code": "camera_action_conflict",
            "severity": "error",
            "message": "Camera instruction conflicts with Action movement.",
        })
    if act_exit and (cam_static or act_static):
        # Leaving a static frame is ordinary staging; it only empties the picture.
        findings.append({
            "code": "subject_leaves_static_frame",
            "severity": "warning",
            "message": "The subject leaves a static frame, so the shot ends on an empty picture; keep it only if that is the intent.",
        })

    # 2b. Transition-intent kinematic consistency checks (time_lapse requires locked camera; whip_pan forbids locked camera)
    t_intent = str(shot.get("transition_intent") or "").strip().lower()
    if t_intent == "time_lapse":
        tl_scope = strip_negated_clauses(" ".join(p for p in (camera, action, raw_prompt) if p) or combined)
        if CAM_MOVE_RE.search(tl_scope):
            findings.append({
                "code": "timelapse_camera_movement",
                "severity": "error",
                "message": "transition_intent='time_lapse' requires a locked-off camera; remove camera pan/tilt/dolly/orbit movement.",
            })
    elif t_intent == "whip_pan":
        wp_scope = strip_negated_clauses(" ".join(p for p in (camera, action, raw_prompt) if p) or combined)
        if CAM_STATIC_RE.search(wp_scope):
            findings.append({
                "code": "whip_pan_locked_camera",
                "severity": "error",
                "message": "transition_intent='whip_pan' conflicts with locked-off/static camera wording.",
            })

    # 2c. The shot asks for a light change while the prompt also pins the light
    if shot_changes_light(shot) or (not action and LIGHT_CHANGE_RE.search(strip_negated_clauses(combined))):
        m = LIGHTING_LOCK_RE.search(combined)
        if m:
            findings.append({
                "code": "light_change_vs_lock",
                "severity": "error",
                "message": f"Shot changes the light but the prompt also says '{m.group(0)}'; lock scene and subjects only.",
            })

    # 2d. An action match has to be cut mid-motion, so a settled ending defeats it
    if t_intent == "action_match":
        m = SETTLED_END_RE.search(strip_negated_clauses(f"{action} ; {_field(shot, 'end_state')}"))
        if m:
            findings.append({
                "code": "action_match_settled_end",
                "severity": "warning",
                "message": f"transition_intent='action_match' cuts mid-motion, but the ending says '{m.group(0)}'.",
            })

    # 2e. Operator notes leaking into the prompt
    note_scope = [raw_prompt] if raw_prompt else [start, light, camera, action, ambient, guard, audio, voice]
    m = next((hit for hit in map(PRODUCER_DIRECTIVE_RE.search, note_scope) if hit), None)
    if m:
        findings.append({
            "code": "producer_directive_leak",
            "severity": "error",
            "message": f"'{m.group(0).strip()}' is a note to the operator, not something to show; move it out of the prompt.",
        })

    # 3. Indoor vs outdoor vocabulary bleed (do NOT strip negations: "no villages or huts" causes pink-elephant bleed)
    indoor_flag = shot.get("indoor")
    indoor_probe = f"{start} {light}" if (start or light) else combined
    if indoor_flag is None:
        indoor_flag = bool(INDOOR_SCENE_RE.search(indoor_probe)) and not bool(WINDOW_OR_OUTSIDE_RE.search(indoor_probe))
    if indoor_flag:
        bleed_scope = f"{start} {ambient} {guard}" if (start or ambient or guard) else combined
        if OUTDOOR_BLEED_RE.search(bleed_scope) or HUT_BLEED_RE.search(bleed_scope) or (
            guard and re.search(r"\bhuts?\b", guard, re.I)
        ):
            findings.append({
                "code": "indoor_outdoor_bleed",
                "severity": "warning",
                "message": "Indoor shot contains outdoor landscape/village/hut anchor or negative-list terms.",
            })

    # 4. No-speech vocal trigger pollution (skip still keyframes unless explicitly marked no_speech)
    no_speech = shot.get("no_speech")
    if no_speech is None:
        if mode == "keyframe":
            no_speech = False
        elif mode in ("r2v-dialogue", *FLOW_MODES):
            no_speech = bool(SPEECH_DENY_RE.search(f"{audio} {voice} {combined}"))
        else:
            no_speech = True
    if no_speech:
        vocal_scope = " ".join(p for p in (start, action, audio, voice) if p) or combined
        vocal_clean = strip_negated_clauses(vocal_scope)
        m = VOCAL_TRIGGER_RE.search(vocal_clean)
        if m:
            findings.append({
                "code": "no_speech_vocal_trigger",
                "severity": "error",
                "message": f"No-speech shot contains vocal trigger '{m.group(0)}' outside negated clauses.",
            })

    # 5. Blank carrier vs read/write action conflict
    if BLANK_CARRIER_LOCK_RE.search(f"{guard} {combined}"):
        rw_scope = strip_negated_clauses(" ".join(p for p in (start, action) if p) or combined)
        m = READ_WRITE_ACTION_RE.search(rw_scope)
        if m:
            findings.append({
                "code": "blank_carrier_read_conflict",
                "severity": "error",
                "message": f"Action '{m.group(0)}' conflicts with blank/no-readable-writing lock.",
            })

    # 6. Menu-style audio options ("choose from:")
    audio_scope = f"{audio} {voice} {raw_prompt}".strip()
    if MENU_AUDIO_RE.search(audio_scope):
        findings.append({
            "code": "menu_choice_audio",
            "severity": "error",
            "message": "Audio prompt uses menu-choice wording ('choose from:') instead of concrete ambience/foley.",
        })

    # 7. CUTS TO leakage into compiled shot prompt (allowed only in legacy or explicit multi_shot=True)
    if mode != "legacy" and not shot.get("multi_shot") and CUTS_TO_RE.search(combined):
        findings.append({
            "code": "cuts_to_leak",
            "severity": "error",
            "message": "Compiled shot prompt contains CUTS TO / next-shot preview that induces early scene cuts.",
        })

    # 8. Cinematography & optical quality warnings
    if mode in ("keyframe", "t2v", "flow-t2v"):
        if VAGUE_STYLE_BUZZ_RE.search(combined) and not CONCRETE_OPTICS_OR_LIGHT_RE.search(combined):
            findings.append({
                "code": "vague_style_without_optics",
                "severity": "warning",
                "message": "Prompt relies on vague style buzzwords (e.g. 'cinematic'/'natural light') without concrete light direction, lens, or atmospheric texture.",
            })

    optics_clean = strip_negated_clauses(combined)
    if CLOSEUP_SHOT_RE.search(optics_clean) and ULTRAWIDE_LENS_RE.search(optics_clean):
        findings.append({
            "code": "closeup_ultrawide_conflict",
            "severity": "warning",
            "message": "Close-up/portrait shot uses an ultra-wide lens that distorts faces; switch to 35mm, 50mm or 85mm.",
        })

    if mode in ("i2v-still", "i2v-action", "i2v-continuous", "openweights-i2v", "openweights-h3", "t2v", "r2v-dialogue", "omni-ref", *FLOW_MODES):
        has_move = cam_move or act_move or (not camera and bool(CAM_MOVE_RE.search(optics_clean)))
        if has_move and STATIC_COMPOSITION_LOCK_RE.search(strip_negated_clauses(f"{start} {raw_prompt}")):
            findings.append({
                "code": "static_composition_vs_camera_move",
                "severity": "warning",
                "message": "Moving camera conflicts with static composition lock ('keep exact composition'/'frame edges identical'); lock scene and lighting instead.",
            })

    # 9. Locked still-life drift triggers (water ripples, sunbeams, light breathing, sunset shifts)
    #    and overhead cavity/hardware/specular glare triggers that induce tail exposure collapse.
    if shot.get("architectural_lock") or shot.get("locked_still"):
        drift_scope = " ".join(p for p in (action, ambient, raw_prompt) if p) or combined
        drift_clean = strip_negated_clauses(drift_scope)
        m = LOCKED_STILL_DRIFT_RE.search(drift_clean)
        if m:
            findings.append({
                "code": "locked_still_drift_trigger",
                "severity": "warning",
                "message": (
                    f"Locked still-life shot contains drift-inducing cue '{m.group(0)}' "
                    "(can trigger water overflow, moving sunbeams, or exposure shifts); use minimal airborne dust instead."
                ),
            })
        cav_scope = " ".join(p for p in (start, action, ambient, raw_prompt) if p) or combined
        cav_clean = strip_negated_clauses(cav_scope)
        mc = LOCKED_STILL_CAVITY_HARDWARE_RE.search(cav_clean)
        if mc:
            findings.append({
                "code": "locked_still_cavity_hardware_risk",
                "severity": "warning",
                "message": (
                    f"Locked still-life prompt includes cavity/hardware/glare item '{mc.group(0)}' "
                    "(induces I2V tail luminance collapse or fine-linkage morphing); use thin flat solid matte objects instead."
                ),
            })

    # 9b. Single-image I2V high-risk 360-orbit / whip-pan / morph-prone handheld props
    if mode in ("i2v-still", "i2v-action", "i2v-continuous", "flow-i2v", "openweights-i2v"):
        i2v_scope = strip_negated_clauses(" ".join(p for p in (camera, action, raw_prompt) if p) or combined)
        mo = I2V_ORBIT_OR_MORPH_PROP_RE.search(i2v_scope)
        if mo:
            findings.append({
                "code": "i2v_orbit_or_morph_prop",
                "severity": "warning",
                "message": (
                    f"Single-image I2V prompt uses high-morph cue '{mo.group(0)}'; "
                    "prefer steady dolly/track/pan and static or rigid props to prevent background/hand warping."
                ),
            })

    # 10-12. Remake & multi-reference omni-ref gates (source brand leak, @imageN alignment, segment duration)
    findings.extend(_check_remake_gates(shot, raw_prompt or combined, mode))

    # 12b. Google Flow (Omni 1.2 / Veo 3.1) specific gates
    findings.extend(_check_flow_gates(shot, raw_prompt or combined, mode))

    # 12c. Hints that never block
    findings.extend(_check_prompt_hints(combined, camera, mode))

    # 13. Word budget warning
    limit = max_words if max_words is not None else DEFAULT_MAX_WORDS.get(mode, 120)
    words = _word_count(raw_prompt or combined)
    if words > limit:
        findings.append({
            "code": "word_budget_exceeded",
            "severity": "warning",
            "message": f"Prompt has {words} words, exceeding {mode} budget of {limit} words (attention dilution risk).",
        })

    return findings


def lint_keyframe_prompt(shot: dict, *, max_words: int | None = None) -> list[dict]:
    """Convenience wrapper to lint a still keyframe prompt for optical/lighting completeness and conflicts."""
    return lint_shot_prompt(shot, mode="keyframe", max_words=max_words)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Lint AI video shot prompts for cross-field conflicts.")
    ap.add_argument("input", type=Path, help="JSON file (shots table {locks,shots}, list of shots, or single shot) or plain .txt prompt")
    ap.add_argument("--mode", default="i2v-action", choices=sorted(DEFAULT_MAX_WORDS))
    ap.add_argument("--max-words", type=int, default=None)
    ap.add_argument("--architectural-lock", action="store_true", help="Apply locked still-life drift-trigger checks.")
    ap.add_argument("--forbidden-terms", default="", help="Comma-separated source brand/copy terms forbidden in output.")
    ap.add_argument("--ref-count", type=int, default=None, help="Declared uploaded reference image count for @imageN checks.")
    ap.add_argument("--visual-policy", default="", help="Optional JSON visual policy override (e.g. '{\"exposure\":\"bright_clear\",\"framing\":\"wide_first\"}').")
    ap.add_argument("--lock-visual-policy", action="store_true", help="Escalate visual_policy findings from warning to error.")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)

    raw = args.input.read_text(encoding="utf-8")
    table_locks: dict = {}
    if args.input.suffix.lower() == ".json":
        loaded = json.loads(raw)
        if isinstance(loaded, dict) and isinstance(loaded.get("shots"), list):
            items = loaded["shots"]
            table_locks = loaded.get("locks") if isinstance(loaded.get("locks"), dict) else {}
        elif isinstance(loaded, list):
            items = loaded
        else:
            items = [loaded]
    else:
        items = [{"id": args.input.stem, "raw_prompt": raw}]

    visual_policy = json.loads(args.visual_policy) if args.visual_policy.strip() else (table_locks.get("visual_policy") or None)
    lock_vp = bool(args.lock_visual_policy or (isinstance(visual_policy, dict) and visual_policy.get("strict")))

    cli_forbidden = [t.strip() for t in args.forbidden_terms.split(",") if t.strip()]
    results = []
    has_error = False
    patched_items = []
    for idx, item in enumerate(items):
        sid = item.get("id") or f"shot-{idx + 1}"
        patched = dict(item)
        if args.architectural_lock and not patched.get("architectural_lock"):
            patched["architectural_lock"] = True
        if cli_forbidden:
            existing = patched.get("forbidden_source_terms") or []
            if isinstance(existing, str):
                existing = [t.strip() for t in existing.split(",") if t.strip()]
            patched["forbidden_source_terms"] = list(dict.fromkeys([*existing, *cli_forbidden]))
        if args.ref_count is not None and patched.get("ref_count") is None:
            patched["ref_count"] = args.ref_count
        patched_items.append(patched)
        issues = lint_shot_prompt(patched, mode=args.mode, max_words=args.max_words)
        if any(x["severity"] == "error" for x in issues):
            has_error = True
        results.append({"id": sid, "issues": issues})

    if visual_policy or any(isinstance(x, dict) and x.get("transition_intent") for x in patched_items):
        seq_issues = lint_shot_sequence(patched_items, visual_policy=visual_policy, locked=lock_vp)
        if seq_issues:
            if any(x["severity"] == "error" for x in seq_issues):
                has_error = True
            results.append({"id": "_sequence", "issues": seq_issues})

    if args.as_json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for row in results:
            for issue in row["issues"]:
                tag = issue.get("shot_id") or row["id"]
                print(f"[{issue['severity'].upper()}] {tag} ({issue['code']}): {issue['message']}")
    return 1 if has_error else 0


if __name__ == "__main__":
    sys.exit(main())
