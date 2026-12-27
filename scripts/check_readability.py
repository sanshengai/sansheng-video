#!/usr/bin/env python3
"""可读性检查：字幕读速／时长／行数、屏幕文字停留、字号（含辅助字 aux>=20px）、术语出现、对齐与重叠。

默认模式为提示级（正常运行退出码为 0；输入读不了或不是 JSON 时退出码为 2）；
加 --strict-alignment 时，命中高亮子串、句引用、卡片溢出、安全区、文字重叠、注音词上屏或字号不达标将返回退出码 1。
用法：python3 check_readability.py timeline.json [--brief brief.md]
      [--audience adult|learners] [--profile-dir 目录] [--film N] [--strict-alignment] [--json]
读速上限可由 profile 的 delivery.caption_cps（default／learners）覆盖。
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# ---- 阈值：与 references/standards.md 「默认值」表保持一致 ----
READ_SPEED_MAX = {'adult': 9.0, 'learners': 7.0}   # 字幕读速上限（字/秒）
CAPTION_MIN_SECONDS = 1.8                           # 字幕单条时长下限
CAPTION_CHARS_PER_LINE = 16                         # 每行字数
CAPTION_MAX_LINES = 2                               # 最多行数
HOLD_MIN_SECONDS = 1.5                              # 停留公式：max(1.5, 字数/4.5 + 1.5)
HOLD_CHARS_PER_SECOND = 4.5  # 屏幕文字的阅读速度（字/秒），比字幕读速慢：观众同时要看画面
HOLD_PAD_SECONDS = 1.5       # 文字出现后找到它、开始读的反应时间
FONT_BASE_SHORT_SIDE = 1080                         # 字号按短边 1080 换算
FONT_MIN_PX = {'hook': 84, 'term': 48, 'cta': 48, 'aux': 20, None: 32}
AUX_ROLE_ALIASES = frozenset({'aux', 'note', 'annotation', 'phonetic', 'gloss', 'citation'})
FONT_TEXTURE_PX = 24                                # 非 aux 角色 <24 只算纹理
STRICT_BLOCKING_KINDS = frozenset({'高亮子串', '句引用', '卡片溢出', '安全区', '文字重叠', '注音词上屏', '字号'})
PORTRAIT_SAFE_X = (120, 940)                        # 9:16 竖版全面屏左右防裁切 + 右侧互动栏安全区（基于 1080 宽）
PORTRAIT_SAFE_Y_MAX = 1600                          # 9:16 竖版底部账号/文案遮挡上限（基于 1920 高）
CARD_EXPLAIN_MAX_CHARS = 56                         # 竖版知识/释义卡片单条说明建议字数上限（防折行溢出）
LEARNER_WORDS = ('学生', '少儿', '儿童', '小学', '初中', 'learners')
EPS = 1e-9

_CJK = re.compile(
    r'[⺀-⿟぀-ヿ㄀-ㄯㆠ-ㇿ㐀-䶿'
    r'一-鿿가-힯豈-﫿\U00020000-\U0003134f]')
_WORD = re.compile(r'[A-Za-z0-9]+')
PAIRED_MARKS = (('《', '》'), ('「', '」'), ('『', '』'), ('（', '）'), ('(', ')'), ('“', '”'), ('【', '】'))
_OPEN_TO_CLOSE = {op: cl for op, cl in PAIRED_MARKS}
_CLOSE_TO_OPEN = {cl: op for op, cl in PAIRED_MARKS}


def find_unpaired_marks(text):
    """检查单条字幕内是否存在未闭合或残缺的成对标点（书名号/引号/括号）；不限制正常标点风格。"""
    if not isinstance(text, str) or not text:
        return []
    stack = []
    broken = []
    for ch in text:
        if ch in _OPEN_TO_CLOSE:
            stack.append(ch)
        elif ch in _CLOSE_TO_OPEN:
            need = _CLOSE_TO_OPEN[ch]
            if stack and stack[-1] == need:
                stack.pop()
            else:
                broken.append(ch)
    broken.extend(stack)
    return broken


def count_chars(text):
    """中日韩字符每个 1；连续拉丁字母或数字串算 1；标点空白不计。"""
    text = text or ''
    return len(_CJK.findall(text)) + len(_WORD.findall(text))


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _notice(at, target, kind, message):
    return {'at': round(at, 3) if at is not None else None,
            'target': target, 'kind': kind, 'message': message}


def read_speed_limits(configuration):
    """profile 的 delivery.caption_cps 覆盖默认读速上限；缺项或非法值沿用默认。"""
    limits = dict(READ_SPEED_MAX)
    cps = ((configuration or {}).get('delivery') or {}).get('caption_cps')
    if isinstance(cps, dict):
        for key, aud in (('default', 'adult'), ('learners', 'learners')):
            v = cps.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                limits[aud] = float(v)
    return limits


def check_captions(events, audience, limits=None):
    out = []
    limit = (limits or READ_SPEED_MAX)[audience]
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        text = ev.get('caption')
        if not isinstance(text, str) or not text.strip():
            continue
        s, e = _num(ev.get('start')), _num(ev.get('end'))
        if s is None or e is None:
            continue
        n, dur = count_chars(text), e - s
        tid = str(ev.get('id', '?'))
        if n == 0:
            continue
        if dur <= 0:
            continue
        if n / dur > limit + EPS:
            need = n / limit
            out.append(_notice(s, tid, '读速',
                f'字幕 {n} 字 / {dur:.2f} 秒 = {n / dur:.1f} 字/秒，超过 {audience} 上限 {limit:g}。'
                f'建议拆成两条或延长到 {need:.1f} 秒。'))
        if dur < CAPTION_MIN_SECONDS - EPS:
            out.append(_notice(s, tid, '时长',
                f'字幕仅停留 {dur:.2f} 秒，短于 {CAPTION_MIN_SECONDS:g} 秒。建议延长到 {CAPTION_MIN_SECONDS:g} 秒以上或与相邻条合并。'))
        cap = CAPTION_CHARS_PER_LINE * CAPTION_MAX_LINES
        if n > cap:
            lines = -(-n // CAPTION_CHARS_PER_LINE)
            out.append(_notice(s, tid, '行数',
                f'字幕 {n} 字，按每行 {CAPTION_CHARS_PER_LINE} 字约 {lines} 行，超过 {CAPTION_MAX_LINES} 行。需要拆条。'))
        broken = find_unpaired_marks(text)
        if broken:
            out.append(_notice(s, tid, '配对标点',
                f'字幕存在未闭合或残缺的成对标点（{"".join(broken)}），建议补齐或清除断行残留。'))
    return out


def required_hold(n):
    return max(HOLD_MIN_SECONDS, n / HOLD_CHARS_PER_SECOND + HOLD_PAD_SECONDS)


def _canon_font_role(raw_role):
    if not isinstance(raw_role, str):
        return None
    low = raw_role.strip().lower()
    if low in AUX_ROLE_ALIASES:
        return 'aux'
    if low in ('hook', 'term', 'cta'):
        return low
    return None


def _check_font_px(px, raw_role, short, at, target, out):
    if px is None or not short:
        return
    norm = px * FONT_BASE_SHORT_SIDE / short
    role = _canon_font_role(raw_role)
    if role == 'aux':
        if norm < FONT_MIN_PX['aux'] - EPS:
            out.append(_notice(
                at, target, '字号',
                f'字号换算到 1080 基准为 {norm:.0f} px，辅助正文（aux）至少需要 {FONT_MIN_PX["aux"]} px'
                f'（低于 {FONT_MIN_PX["aux"]} px 在 yuv420p 与移动端视口下易发糊）。',
            ))
    elif norm < FONT_TEXTURE_PX - EPS:
        out.append(_notice(at, target, '字号',
            f'字号换算到 1080 基准为 {norm:.0f} px，低于 {FONT_TEXTURE_PX}，只算纹理，不能当作要读的字。'))
    elif norm < FONT_MIN_PX[role] - EPS:
        out.append(_notice(at, target, '字号',
            f'字号换算到 1080 基准为 {norm:.0f} px，{role or "正文"}建议至少 {FONT_MIN_PX[role]} px。'))


def check_reads(shots, canvas, extra_texts=None):
    out = []
    short = None
    if (isinstance(canvas, (list, tuple)) and len(canvas) == 2
            and all(_num(x) and x > 0 for x in canvas)):
        short = min(canvas)
    for shot in shots or []:
        if not isinstance(shot, dict):
            continue
        sid = str(shot.get('id', '?'))
        for i, r in enumerate(shot.get('reads') or []):
            if not isinstance(r, dict):
                continue
            target = f'{sid}.read{i + 1}'
            s, e = _num(r.get('start')), _num(r.get('end'))
            reveal = _num(r.get('revealCompleteAt'))
            if reveal is None:
                reveal = s
            text = r.get('text')
            if isinstance(text, str) and text.strip() and e is not None and reveal is not None:
                n = count_chars(text)
                need, have = required_hold(n), e - reveal
                if have < need - EPS:
                    out.append(_notice(reveal, target, '停留',
                        f'屏幕文字 {n} 字，完全显示后只停留 {have:.2f} 秒，按公式应有 {need:.1f} 秒。'
                        f'建议延长到 {need:.1f} 秒或精简文字。'))
            px = _num(r.get('text_px') if r.get('text_px') is not None else r.get('font_px'))
            at = s if s is not None else reveal
            _check_font_px(px, r.get('role'), short, at, target, out)
    if isinstance(extra_texts, list):
        for idx, item in enumerate(extra_texts, 1):
            if not isinstance(item, dict):
                continue
            px = _num(item.get('text_px') if item.get('text_px') is not None else item.get('font_px'))
            if px is None:
                continue
            tid = str(item.get('id') or f'text{idx}')
            at = _num(item.get('from') if item.get('from') is not None else item.get('start'))
            _check_font_px(px, item.get('role'), short, at, tid, out)
    return out


def section(md, title):
    m = re.search(r'^##[ \t]+' + re.escape(title) + r'[ \t]*$', md, re.M)
    if not m:
        return ''
    rest = md[m.end():]
    n = re.search(r'^##[ \t]+', rest, re.M)
    return rest[:n.start()] if n else rest


FILM_LINE = re.compile(r'^\s*(?:[-*+]\s*)?第\s*(\d+)\s*条\s*[:：]\s*(.*)$')


def parse_terms(body, film=None):
    """拆出术语。系列制作单按「第 N 条：术语」逐条写，给 film 时只取那一条。"""
    body = body.strip()
    if not body or re.sub(r'[\s。.\-*「」]', '', body) == '无':
        return []
    lines = body.splitlines()
    if any(FILM_LINE.match(line) for line in lines):
        picked = [m.group(2) for m in map(FILM_LINE.match, lines)
                  if m and (film is None or int(m.group(1)) == film)]
        body = '\n'.join(picked)
    terms = []
    for part in re.split(r'[,，、;；\n]+', body):
        part = re.sub(r'^\s*(?:[-*+]|\d+[.、)])\s*', '', part).strip()
        part = part.strip('「」“”"\'`*。. ')
        if part and part != '无':
            terms.append(part)
    return terms


def check_terms(terms, events, shots):
    texts = []
    for ev in events or []:
        if isinstance(ev, dict) and isinstance(ev.get('caption'), str):
            texts.append(ev['caption'])
    for shot in shots or []:
        if isinstance(shot, dict):
            for r in shot.get('reads') or []:
                if isinstance(r, dict) and isinstance(r.get('text'), str):
                    texts.append(r['text'])
    blob = '\n'.join(texts).lower()
    return [_notice(None, f'术语「{t}」', '术语',
                    f'术语「{t}」未在字幕或画面文字中出现。建议在字幕或 reads 的 text 中显示它。')
            for t in terms if t.lower() not in blob]


NEGATION = re.compile(r'(非|不是|不含|无|不面向)$')


def _learner_word(text):
    """返回文中第一个未被否定的学生少儿词；「非学生」「不面向少儿」不算。"""
    for w in LEARNER_WORDS:
        for m in re.finditer(re.escape(w), text):
            if not NEGATION.search(text[max(0, m.start() - 4):m.start()]):
                return w
    return None


def pick_audience(arg, brief_text):
    if arg:
        return arg, '命令行 --audience'
    if brief_text is not None:
        ctx = section(brief_text, '观看情境')
        line = re.search(r'受众\s*[:：]\s*([^\n]+)', ctx)
        if line:
            w = _learner_word(line.group(1))
            return ('learners', f'制作单「受众：」含「{w}」') if w else ('adult', '制作单「受众：」未写学生少儿')
        w = _learner_word(ctx)
        if w:
            return 'learners', f'制作单「观看情境」含「{w}」'
        return 'adult', '制作单「观看情境」未提学生少儿，默认成人'
    return 'adult', '未给 --audience 与 --brief，默认成人'


def _span_matches_host(token: str, host_text: str) -> bool:
    """Latin/ASCII spans require whole-word match (catching lemma 'sail' vs 'sailed'); CJK uses exact substring."""
    if re.fullmatch(r"[A-Za-z0-9]+(?:['\- ][A-Za-z0-9]+)*", token):
        return bool(re.search(rf"\b{re.escape(token)}\b", host_text))
    return token in host_text


def _chops_cjk_reduplication(token: str, host_text: str) -> str | None:
    """Detect AABB reduplication substring chops like highlighting '规矩' inside '规规矩矩'."""
    if len(token) < 2 or not _CJK.search(token):
        return None
    idx = host_text.find(token)
    while idx != -1:
        end = idx + len(token)
        if idx > 0 and end < len(host_text):
            if host_text[idx - 1] == token[0] and host_text[end] == token[-1]:
                return host_text[idx - 1:end + 1]
        idx = host_text.find(token, idx + 1)
    return None


def check_script_alignment(timeline):
    """检查双语/教学字幕与知识卡对齐：高亮词 spans 原文子串、叠词半词切分与高频复现、句引用完整性、竖版安全区与卡片溢出。"""
    if not isinstance(timeline, dict):
        return []
    out = []
    events = timeline.get('events') or []
    if not isinstance(events, list):
        raise TypeError('events must be a list')
    event_ids = set()
    hl_counts: dict[str, int] = {}
    for ev in events:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get('id', '?'))
        event_ids.add(eid)
        at = _num(ev.get('start'))
        host_text = ev.get('text') if isinstance(ev.get('text'), str) else ev.get('caption')
        spans = ev.get('spans') or ev.get('highlights')
        if spans is not None:
            if not isinstance(spans, list):
                raise TypeError('spans must be a list')
            for sp in spans:
                token = sp.get('text') if isinstance(sp, dict) else sp
                if isinstance(token, str) and token.strip() and isinstance(host_text, str):
                    tok = token.strip()
                    if not _span_matches_host(tok, host_text):
                        out.append(_notice(
                            at, eid, '高亮子串',
                            f'高亮词「{tok}」不是本句原文「{host_text}」的精确子串（常见于词形变形未对齐），渲染将漏高亮或错位。',
                        ))
                    else:
                        chopped = _chops_cjk_reduplication(tok, host_text)
                        if chopped:
                            out.append(_notice(
                                at, eid, '高亮半词',
                                f'高亮词「{tok}」切中叠词「{chopped}」中段，易造成半词变色；建议标完整词或改标核心判断/动作。',
                            ))
                        hl_counts[tok] = hl_counts.get(tok, 0) + 1
    if len(events) >= 6:
        for tok, cnt in sorted(hl_counts.items()):
            if cnt > 3:
                out.append(_notice(
                    None, f'高亮「{tok}」', '高亮复现',
                    f'同一高亮词「{tok}」在全片重复高亮 {cnt} 次，易冲淡划重点效果；建议首现标注、复现留给信息增量词。',
                ))

    notes = timeline.get('notes') or timeline.get('teaching_points') or []
    if not isinstance(notes, list):
        raise TypeError('notes/teaching_points must be a list')
    for idx, note in enumerate(notes, 1):
        if not isinstance(note, dict):
            continue
        nid = str(note.get('id') or f'note{idx}')
        at = _num(note.get('start'))
        ref = note.get('sentence_ref') or note.get('event_ref')
        if isinstance(ref, str) and ref.strip() and event_ids and ref not in event_ids:
            out.append(_notice(
                at, nid, '句引用',
                f'知识卡引用的句子 ID「{ref}」在 events 中不存在，会导致回看定位或时间轴失配。',
            ))
        explain = note.get('explain_zh') or note.get('explain')
        if isinstance(explain, str) and explain.strip():
            n_chars = count_chars(explain)
            limit = int(note.get('max_explain_chars') or CARD_EXPLAIN_MAX_CHARS)
            if n_chars > limit:
                out.append(_notice(
                    at, nid, '卡片溢出',
                    f'卡片释义共 {n_chars} 字，超过竖版单卡建议上限 {limit} 字，易发生底边裁切或压线。',
                ))

    canvas = timeline.get('canvas')
    if (isinstance(canvas, (list, tuple)) and len(canvas) == 2
            and all(_num(x) and x > 0 for x in canvas) and canvas[0] < canvas[1]):
        w_scale = canvas[0] / 1080.0
        h_scale = canvas[1] / 1920.0
        min_x = PORTRAIT_SAFE_X[0] * w_scale
        max_x = PORTRAIT_SAFE_X[1] * w_scale
        max_y = PORTRAIT_SAFE_Y_MAX * h_scale
        safe_box = timeline.get('safe_area')
        if isinstance(safe_box, dict):
            x0, x1, y1 = _num(safe_box.get('x_min')), _num(safe_box.get('x_max')), _num(safe_box.get('y_max'))
            if (x0 is not None and x0 < min_x - EPS) or (x1 is not None and x1 > max_x + EPS) or (y1 is not None and y1 > max_y + EPS):
                out.append(_notice(
                    None, 'safe_area', '安全区',
                    f'竖版安全区声明超出 20:9 全面屏与平台控件安全带（建议 x {min_x:.0f}--{max_x:.0f}, y <= {max_y:.0f}）。',
                ))
    return out


def check_text_overlaps(timeline):
    """检查同时间段内是否存在两处屏幕文字包围盒重叠（box 交叠 >10%）或同一文案被重复叠绘（重影隐患）。"""
    if not isinstance(timeline, dict):
        return []
    out = []
    entries = []  # (scope, target_id, start, end, text_norm, box_or_none, allow_dup)

    raw_texts = timeline.get('texts') or []
    if isinstance(raw_texts, list):
        for idx, item in enumerate(raw_texts, 1):
            if not isinstance(item, dict) or item.get('allow_overlap') is True:
                continue
            s = _num(item.get('from') if item.get('from') is not None else item.get('start'))
            e = _num(item.get('to') if item.get('to') is not None else item.get('end'))
            if s is None or e is None or e <= s:
                continue
            tid = str(item.get('id') or f'text{idx}')
            txt = str(item.get('text') or '').strip()
            box = item.get('box')
            b_tuple = None
            if isinstance(box, (list, tuple)) and len(box) == 4 and all(_num(v) is not None for v in box):
                bx, by, bw, bh = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
                if bw > 0 and bh > 0:
                    b_tuple = (bx, by, bx + bw, by + bh)
            entries.append(('global', tid, s, e, txt, b_tuple, bool(item.get('allow_duplicate'))))

    for shot in timeline.get('shots') or []:
        if not isinstance(shot, dict):
            continue
        sid = str(shot.get('id', '?'))
        for idx, r in enumerate(shot.get('reads') or [], 1):
            if not isinstance(r, dict) or r.get('allow_overlap') is True:
                continue
            s, e = _num(r.get('start')), _num(r.get('end'))
            if s is None or e is None or e <= s:
                continue
            tid = f'{sid}.read{idx}'
            txt = str(r.get('text') or '').strip()
            box = r.get('box')
            b_tuple = None
            if isinstance(box, (list, tuple)) and len(box) == 4 and all(_num(v) is not None for v in box):
                bx, by, bw, bh = (float(box[0]), float(box[1]), float(box[2]), float(box[3]))
                if bw > 0 and bh > 0:
                    b_tuple = (bx, by, bx + bw, by + bh)
            entries.append((f'shot:{sid}', tid, s, e, txt, b_tuple, bool(r.get('allow_duplicate'))))

    for i in range(len(entries)):
        sc1, id1, s1, e1, t1, b1, dup1 = entries[i]
        for j in range(i + 1, len(entries)):
            sc2, id2, s2, e2, t2, b2, dup2 = entries[j]
            ov_start = max(s1, s2)
            if min(e1, e2) - ov_start <= 0.02:
                continue
            if b1 is not None and b2 is not None:
                ix1, iy1 = max(b1[0], b2[0]), max(b1[1], b2[1])
                ix2, iy2 = min(b1[2], b2[2]), min(b1[3], b2[3])
                if ix2 > ix1 and iy2 > iy1:
                    inter = (ix2 - ix1) * (iy2 - iy1)
                    min_area = max(1.0, min((b1[2] - b1[0]) * (b1[3] - b1[1]), (b2[2] - b2[0]) * (b2[3] - b2[1])))
                    if inter / min_area > 0.10:
                        out.append(_notice(
                            ov_start, f'{id1}+{id2}', '文字重叠',
                            f'屏幕文字「{t1[:18] or id1}」与「{t2[:18] or id2}」在同一时段区域重叠（{inter / min_area:.0%}），易造成重影或压字。',
                        ))
                        continue
            if sc1 == sc2 and t1 and t1 == t2 and not (dup1 or dup2):
                out.append(_notice(
                    ov_start, f'{id1}+{id2}', '文字重叠',
                    f'同一文字「{t1[:20]}」在同一时段被重复渲染两次，易产生叠字重影。',
                ))
    return out


def _extract_phonetic_only_tokens(display_ref, tts_say):
    """Compare canonical `display_ref` and phonetic `tts_say` to extract substitution-only characters/bigrams."""
    if not isinstance(display_ref, str) or not isinstance(tts_say, str):
        return set()
    d_cjk = ''.join(_CJK.findall(display_ref))
    s_cjk = ''.join(_CJK.findall(tts_say))
    if not d_cjk or not s_cjk or d_cjk == s_cjk:
        return set()
    tokens = set()
    if len(d_cjk) == len(s_cjk):
        idx = 0
        while idx < len(d_cjk):
            if d_cjk[idx] != s_cjk[idx]:
                j = idx + 1
                while j < len(d_cjk) and d_cjk[j] != s_cjk[j]:
                    j += 1
                sub = s_cjk[idx:j]
                if sub not in display_ref:
                    if len(sub) >= 2:
                        tokens.add(sub)
                    else:
                        # Include 1-char neighbor context from tts_say so common single characters do not false-positive
                        lo = max(0, idx - 1)
                        hi = min(len(s_cjk), j + 1)
                        ctx = s_cjk[lo:hi]
                        if len(ctx) >= 2 and ctx not in display_ref:
                            tokens.add(ctx)
                        elif sub not in d_cjk:
                            tokens.add(sub)
                idx = j
            else:
                idx += 1
    else:
        for ch in set(s_cjk) - set(d_cjk):
            if ch not in display_ref and ch != '零':
                tokens.add(ch)
    return tokens


def check_phonetic_leak(timeline):
    """检查双轨文本（display_text vs say/tts_text）工程中是否存在 TTS 同音注音替换词误烧上屏。"""
    if not isinstance(timeline, dict):
        return []
    out = []
    for idx, ev in enumerate(timeline.get('events') or [], 1):
        if not isinstance(ev, dict):
            continue
        tid = str(ev.get('id') or f'event{idx}')
        at = _num(ev.get('start'))
        say = ev.get('say') or ev.get('tts_text') or ev.get('phonetic_text')
        disp_ref = ev.get('display_text') or ev.get('script_text')
        cap = ev.get('caption') if isinstance(ev.get('caption'), str) else ''
        if not isinstance(say, str) or not say.strip():
            continue
        if isinstance(disp_ref, str) and disp_ref.strip():
            for tok in sorted(_extract_phonetic_only_tokens(disp_ref, say)):
                if tok and tok in cap:
                    out.append(_notice(
                        at, tid, '注音词上屏',
                        f'上屏字幕出现了仅用于 TTS 发音引导的替换词「{tok}」（规范原字应以 display_text 为准）。',
                    ))
        elif cap and cap.strip() == say.strip() and ev.get('has_phonetic_patch') is True:
            out.append(_notice(
                at, tid, '注音词上屏',
                '事件标记了发音替换（has_phonetic_patch=true），但上屏 caption 与 TTS say 完全相同，疑似漏还原规范原字。',
            ))
    return out


def run(timeline, brief_text=None, audience=None, limits=None, film=None):
    aud, src = pick_audience(audience, brief_text)
    events = timeline.get('events') if isinstance(timeline, dict) else None
    shots = timeline.get('shots') if isinstance(timeline, dict) else None
    canvas = timeline.get('canvas') if isinstance(timeline, dict) else None
    texts = timeline.get('texts') if isinstance(timeline, dict) else None
    notices = (
        check_captions(events, aud, limits)
        + check_reads(shots, canvas, extra_texts=texts)
        + check_script_alignment(timeline)
        + check_text_overlaps(timeline)
        + check_phonetic_leak(timeline)
    )
    if brief_text is not None:
        notices += check_terms(parse_terms(section(brief_text, '术语'), film), events, shots)
    notices.sort(key=lambda n: (n['at'] is None, n['at'] or 0))
    return {'audience': aud, 'audience_source': src, 'notices': notices, 'count': len(notices)}


def main(argv=None):
    ap = argparse.ArgumentParser(description='可读性提示检查（提示级，不拦截）')
    ap.add_argument('timeline')
    ap.add_argument('--brief')
    ap.add_argument('--audience', choices=('adult', 'learners'))
    ap.add_argument('--profile-dir')
    ap.add_argument('--film', type=int, help='系列制作单里只核对第 N 条的术语')
    ap.add_argument('--strict-alignment', action='store_true',
                    help='若命中高亮子串、句引用、卡片溢出、安全区、文字重叠、注音词上屏或字号问题则返回退出码 1（用于批产前置闸门）')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    try:
        timeline = json.loads(Path(a.timeline).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        print(f'无法读取时间线 {a.timeline}：{exc}', file=sys.stderr)
        return 2
    brief_text = None
    if a.brief:
        try:
            brief_text = Path(a.brief).read_text(encoding='utf-8')
        except OSError as exc:
            print(f'无法读取制作单 {a.brief}：{exc}', file=sys.stderr)
            return 2
    try:
        sys.path.insert(0, str(ROOT))
        from setup import profile  # setup.py 的 main 受 __name__ 保护
        prof = profile(a.profile_dir)
    except (OSError, ValueError) as exc:
        print(f'profile 读取失败：{exc}', file=sys.stderr)
        return 2
    try:
        res = run(timeline, brief_text, a.audience,
                  read_speed_limits(prof['configuration'] if prof else None), a.film)
    except (TypeError, AttributeError, KeyError, ValueError) as exc:
        print(f'时间线格式不对，无法检查：{exc}', file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({'audience': res['audience'], 'notices': res['notices'],
                          'count': res['count']}, ensure_ascii=False, indent=2))
    else:
        print(f"受众：{res['audience']}（{res['audience_source']}）")
        for n in res['notices']:
            at = '--' if n['at'] is None else f"{n['at']:.2f}s"
            print(f"[{at}] {n['target']} {n['kind']}：{n['message']}")
        print(f"共 {res['count']} 条提示（提示级，不拦截）。")
    if a.strict_alignment and any(n['kind'] in STRICT_BLOCKING_KINDS for n in res['notices']):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
