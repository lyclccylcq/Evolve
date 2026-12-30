"""新简报只展示模型实际给出的判断。保留旧版简报的兼容读取。"""
import re


_VERDICTS = {'keep': '保留当前重量', 'adjust': '建议调整', 'insufficient': '信息不足'}


def ai_opinion(result, *, detailed=False):
    review = result['ai_review']
    title = 'AI 复核'
    if detailed:
        title += ' · ' + review['completed_at'][:16].replace('T', ' ')
    lines = [title]
    for item in review['weight_reviews']:
        lines.append(f"{item['exercise']} · {_VERDICTS[item['verdict']]}。{item['reason']}")
    if detailed:
        if review['reason'] not in (item['reason'] for item in review['weight_reviews']):
            lines.append(review['reason'])
    else:
        if not review['weight_reviews']:
            lines.append(_brief_sentence(result['summary']))
        tip = _brief_sentence(result['attention'])
        if tip not in lines and not re.search(r'公斤|千克|kg|加重|增重|加量|冲极限|力竭', tip, re.I):
            lines.append(tip)
    return '\n'.join(lines)


def _brief_sentence(text):
    text = re.sub(r'^(?:本次情况|需要注意|一句话总结|训练总结|下一步|建议|总结|评价)[：:\s]+', '', text)
    return re.split(r'(?<=[。！？!?])', text, 1)[0].strip()


def _previous_sets(session, ex, recent):
    """Compare only earlier sessions with the same movement, set count and load sequence."""
    for past in recent:
        if (not past.get("date") or past["date"] >= session.get("date", "")
                or past.get("id") == session.get("id") or past.get("status", "done") != "done"):
            continue
        matches = [p for p in past["exercises"] if p["kind"] == ex["kind"] and p["name"] == ex["name"]]
        if len(matches) == 1 and [s["weight"] for s in matches[0]["sets"]] == [s["weight"] for s in ex["sets"]]:
            return matches[0]["sets"]
    return []


def _focus(session, recent=()):
    """Pick one useful coaching point. A missing log is not evidence of a missed set."""
    points = []
    for ex in session["exercises"]:
        sets = ex["sets"]
        if not sets or ex["kind"] not in ("strength", "core", "cardio"):
            continue
        name = ex["name"] if len(ex["name"]) <= 12 else "这个动作"

        def offer(priority, signal, comment, tip):
            points.append((priority, dict(name=name, signal=signal, comment=comment, tip=tip)))

        rpes = [s["rpe"] for s in sets if s.get("rpe")]
        if rpes and max(rpes) >= 9:
            offer(10, "hard", f"{name}这次挺吃力，强度已经够了。",
                  "下次把节奏放慢一点。" if ex["kind"] == "cardio" else
                  "下次组间多歇一会。" if str(ex["target_reps"]).endswith("秒") else "下次每组留一两次余力。")
            continue
        target = str(ex["target_reps"]).strip()
        if ex["kind"] == "cardio":
            duration = re.fullmatch(r"(\d+)\s*(?:分钟|min)?", target, re.I)
            if duration and int(duration[1]) > 0:
                minutes = sum(s["reps"] for s in sets)
                if minutes >= int(duration[1]):
                    offer(4, "duration", f"{name}这次的量够了，先不用加时间。", "下次留意后半程还能不能说整句。")
                else:
                    offer(3, "short", f"{name}按记录看量偏少，还看不出强度。", "下次记一下结束时有多累。")
            else:
                offer(1, "sparse", f"只看时长，还不好判断{name}的强度。", "下次记一下结束时有多累。")
            continue
        reps = [s["reps"] for s in sets]
        same_load = len({s["weight"] for s in sets}) == 1
        goal = re.fullmatch(r"(\d+)(?:\s*[-~–至]\s*(\d+))?\s*(次|秒|s)?", target, re.I)
        timed = bool(goal and goal[3] in ("秒", "s", "S"))
        full = len(sets) >= ex["target_sets"]
        if same_load and len(sets) > 1 and reps[0] - reps[-1] >= max(2, reps[0] * .2):
            offer(9, "drop", f"{name}后劲有点跟不上，开头可能太拼了。",
                  "下次第一组别撑到极限。" if timed else "下次第一组留一两次余力。")
        if not full:
            offer(2, "sparse", f"{name}只看这几组，还不好判断后劲。", "下次记一下最后一组有多吃力。")
            continue
        if not goal:
            offer(2, "sparse", f"{name}的强度还不好判断。", "下次记一下最后一组有多吃力。")
            continue
        if ex["target_weight"] and max(s["weight"] for s in sets) < ex["target_weight"]:
            offer(6, "lighter", f"{name}今天用得轻些，还看不出原重量稳不稳。", "下次记一下最后一组还剩多少力。")
            continue
        if min(reps) < int(goal[1]):
            offer(7, "below", f"{name}这个目标还有点勉强。",
                  "下次先把每组时间撑稳。" if timed else "下次先把每组次数做稳，再考虑加重。")
            continue
        previous = _previous_sets(session, ex, recent)
        if previous and sum(reps) > sum(s["reps"] for s in previous):
            gain = "撑得更久" if timed else "做得更多"
            offer(8, "progress", f"{name}同样重量比上次{gain}，有进步。",
                  "下次试着让前后几组一样稳。")
        if len(rpes) == len(sets) and max(rpes) <= 7:
            offer(6, "reserve", f"{name}练到最后还有余力，强度挺合适。",
                  "下次留意最后一组还能撑多久。" if timed else "下次最后一组可以试着多做一次。")
        elif len(sets) > 1 and same_load and min(reps) == max(reps):
            offer(5, "steady", f"{name}最后一组跟开头一样，后劲挺足。",
                  "下次记一下最后一组有多吃力。" if timed else "下次留意最后一组还能做几次。")
        else:
            offer(3, "goal", f"{name}这次的量够了，强度还得看体感。", "下次记一下最后一组有多吃力。")
    if points:
        return max(points, key=lambda point: point[0])[1]
    if any(ex["sets"] for ex in session["exercises"]):
        return dict(name="", signal="sparse", comment="只看热身和拉伸，还判断不了主训练的强度。",
                    tip="下次记一下主训练最吃力的那组。")
    return dict(name="", signal="sparse", comment="今天没记组次，还看不出练得怎么样。", tip="下次先把第一组记下来。")


def _line(text, limit, fallback):
    # Ignore boilerplate and overlong sentences instead of cutting off half a thought.
    line = re.sub(r'[\*#>]', '', text).strip()
    line = re.sub(r'^(?:本次情况|需要注意|一句话总结|训练总结|下一步|建议|总结|评价)\s*[：:]?\s*', '', line)
    line = re.split(r'[。！？!?\n；;]', line, 1)[0].strip(' ，,')
    if (not 4 <= len(line) <= limit or re.search(
            r'复核|复评|已核对|整体|总体|综上|表现出色|再接再厉|继续加油|值得肯定|核心建议|注意.*完成情况|'
            r'闭环|执行力|完成度|保持当前计划|查看实际记录|结构化|[：:]|[①②]|^\d+[、.]', line)):
        return fallback
    return line + '。'


_JUDGMENTS = {
    "hard": "吃力|勉强|强度偏高|太拼|余力不多",
    "drop": "后劲|掉得|开头.*猛|前面.*拼",
    "progress": "进步|比上次.*更稳|比上次.*有提升",
    "reserve": "有余力|有富余|轻松|强度.*合适|应付得来",
    "steady": "挺稳|很稳|节奏稳|稳得住|后劲足",
    "below": "勉强|偏难|偏高|吃力",
    "duration": "量够|时长.*够|不用加时间",
    "short": "量偏少|不好判断",
    "goal": "量够|强度.*看体感",
}


def short_feedback(session, result, adopted, recent=()):
    focus = _focus(session, recent)
    first, tip = focus["comment"], focus["tip"]
    candidate = _line(result.get("summary", ""), 32, "")
    advice = _line(result.get("attention", ""), 28, "")
    signal, name = focus["signal"], focus["name"]
    # A fluent recap or a generic compliment still isn't a judgment about this performance.
    if (signal in _JUDGMENTS and name in candidate and re.search(_JUDGMENTS[signal], candidate)
            and not re.search(r"\d|、|公斤|kg|动作标准|姿势|受伤|疼痛|力竭|疲劳|已调整|已修改|加重|加量", candidate, re.I)
            and ("上次" not in candidate or signal == "progress")):
        first = candidate
        if (advice != first and re.search("留|歇|休息|试|放慢|记下|记一|控制|减慢|刻意|放缓", advice)
                and not re.search(r"\d|公斤|千克|kg|加重|加量|增重|增加|加大|提重|冲|力竭|另外|同时|再来|多做|再加", advice, re.I)):
            tip = advice
    if signal in ("reserve", "steady", "progress", "goal"):
        target = next((t for t in adopted if t.startswith(name + "下次 ") and len(t) <= 24), None)
        if target:
            tip = target + "，先试一组。"
    return first + "\n" + tip
