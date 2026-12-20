import streamlit as st
import json
import os
import glob
import io
import re
import tokenize
import requests

# --- ページ設定 ---
st.set_page_config(page_title="AI実装検定S級 実装対策アプリ", layout="wide")

# --- カスタムCSS（高コントラスト・ダーク配色 ＋ スマホ横画面での上下レイアウト対応） ---
st.markdown(
    """
    <style>
    /* コードブロック全体の背景・枠線 */
    div[data-testid="stCode"],
    div[data-testid="stCodeBlock"] {
        background-color: #161b22 !important;
        border: 1px solid #30363d !important;
        border-radius: 8px !important;
    }
    div[data-testid="stCode"] pre,
    div[data-testid="stCodeBlock"] pre,
    .stCode pre {
        background-color: #161b22 !important;
        color: #eef2f6 !important;
        font-size: 0.95rem !important;
        line-height: 1.6 !important;
    }
    div[data-testid="stCode"] code,
    div[data-testid="stCodeBlock"] code,
    .stCode code {
        background-color: transparent !important;
        color: #eef2f6 !important;
    }
    /* コピーボタンを見やすく調整 */
    div[data-testid="stCode"] button,
    div[data-testid="stCodeBlock"] button {
        color: #e6edf3 !important;
    }
    /* シンタックスハイライト（Prism / Highlight.js 両対応） */
    /* 日本語コメントは斜体を解除し、くすまない明るめの緑に調整 */
    div[data-testid="stCode"] .token.comment,
    div[data-testid="stCodeBlock"] .token.comment,
    div[data-testid="stCode"] .hljs-comment {
        color: #8fd19e !important;
        font-style: normal !important;
    }
    div[data-testid="stCode"] .token.keyword,
    div[data-testid="stCodeBlock"] .token.keyword,
    div[data-testid="stCode"] .hljs-keyword {
        color: #79c0ff !important;
    }
    div[data-testid="stCode"] .token.string,
    div[data-testid="stCodeBlock"] .token.string,
    div[data-testid="stCode"] .hljs-string {
        color: #ffbe7b !important;
    }
    div[data-testid="stCode"] .token.number,
    div[data-testid="stCodeBlock"] .token.number,
    div[data-testid="stCode"] .token.boolean,
    div[data-testid="stCode"] .hljs-number {
        color: #d2a8ff !important;
    }
    div[data-testid="stCode"] .token.function,
    div[data-testid="stCodeBlock"] .token.function,
    div[data-testid="stCode"] .hljs-title {
        color: #ffea94 !important;
    }
    div[data-testid="stCode"] .token.class-name,
    div[data-testid="stCodeBlock"] .token.class-name,
    div[data-testid="stCode"] .token.builtin {
        color: #6be5d2 !important;
    }
    div[data-testid="stCode"] .token.operator,
    div[data-testid="stCodeBlock"] .token.operator,
    div[data-testid="stCode"] .token.punctuation {
        color: #eef2f6 !important;
    }

    /* スマホ縦・横画面（幅1024px以下）では実装コードと選択肢を自動で上下配置にする */
    @media (max-width: 1024px) {
        div[data-testid="stHorizontalBlock"]:has(.code-ans-marker) {
            flex-direction: column !important;
        }
        div[data-testid="stHorizontalBlock"]:has(.code-ans-marker) > div[data-testid="stColumn"],
        div[data-testid="stHorizontalBlock"]:has(.code-ans-marker) > div[data-testid="column"] {
            width: 100% !important;
            flex: 1 1 100% !important;
            min-width: 100% !important;
        }
        div[data-testid="stCode"] pre,
        div[data-testid="stCodeBlock"] pre,
        .stCode pre {
            font-size: 0.84rem !important;
            line-height: 1.5 !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

QUESTIONS_DIR = "questions"
PROGRESS_FILE = "progress_s.json"
GIST_FILENAME = "progress_s.json"
BLANK_PATTERN = re.compile(r"\[ [ア-ン] \]")


# --- 本番モード用：コード内コメントの自動除去 ---
def strip_comments_for_exam(code: str) -> str:
    """
    空欄プレースホルダ（[ ア ] 等）を含まない Python コメント（# ...）を安全に除去する。
    - 文字列リテラル内の '#' は誤除去しない（tokenize ベース）
    - 複数行にわたる設問コメントの途中に空欄がある場合、その連続コメントブロック全体を保持する
    """
    if not code:
        return code

    lines = code.splitlines()
    remove_ranges = {}  # line_idx -> col_start（インラインコメント用）
    pure_comment_lines = set()

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                line_idx = tok.start[0] - 1
                col_start = tok.start[1]
                prefix = lines[line_idx][:col_start]
                if prefix.strip() == "":
                    pure_comment_lines.add(line_idx)
                else:
                    if not BLANK_PATTERN.search(tok.string):
                        remove_ranges[line_idx] = col_start
    except tokenize.TokenError:
        for idx, line in enumerate(lines):
            if line.lstrip().startswith("#"):
                pure_comment_lines.add(idx)

    # 連続する単独コメント行をブロック化し、空欄を含むブロックは丸ごと保持する
    lines_to_drop = set()
    sorted_pure = sorted(pure_comment_lines)
    i = 0
    while i < len(sorted_pure):
        block = [sorted_pure[i]]
        while i + 1 < len(sorted_pure) and sorted_pure[i + 1] == sorted_pure[i] + 1:
            i += 1
            block.append(sorted_pure[i])
        has_blank = any(BLANK_PATTERN.search(lines[ln]) for ln in block)
        if not has_blank:
            lines_to_drop.update(block)
        i += 1

    new_lines = []
    for idx, line in enumerate(lines):
        if idx in lines_to_drop:
            continue
        if idx in remove_ranges:
            line = line[:remove_ranges[idx]].rstrip()
        new_lines.append(line)

    # 連続する空行を最大1行に整理し、先頭・末尾の余計な空行を削除
    cleaned = []
    prev_blank = True
    for line in new_lines:
        is_blank = (line.strip() == "")
        if is_blank and prev_blank:
            continue
        cleaned.append(line)
        prev_blank = is_blank
    while cleaned and cleaned[-1].strip() == "":
        cleaned.pop()

    return "\n".join(cleaned)


# --- GitHub Gist 設定の取得 ---
def get_gist_config():
    """Streamlit Secrets から GITHUB_TOKEN と GIST_ID を取得する"""
    try:
        token = st.secrets.get("GITHUB_TOKEN", "")
        gist_id = st.secrets.get("GIST_ID", "")
        if token and gist_id:
            return str(token).strip(), str(gist_id).strip()
    except Exception:
        pass
    return None, None


def _parse_progress_dict(data):
    if not isinstance(data, dict):
        data = {}
    return {
        "review_marks": set(data.get("review_marks", [])),
        "solved_ids": set(data.get("solved_ids", [])),
        "last_chapter": data.get("last_chapter"),
        "last_q_id": data.get("last_q_id"),
    }


def _load_from_gist(token, gist_id):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
    }
    resp = requests.get(
        f"https://api.github.com/gists/{gist_id}",
        headers=headers,
        timeout=6,
    )
    resp.raise_for_status()
    files = resp.json().get("files", {})
    file_obj = files.get(GIST_FILENAME)
    if not file_obj and files:
        file_obj = next(iter(files.values()))
    if file_obj and file_obj.get("content"):
        return json.loads(file_obj["content"])
    return {}


def _save_to_gist(token, gist_id, payload):
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
    }
    body = {
        "files": {
            GIST_FILENAME: {
                "content": json.dumps(payload, ensure_ascii=False, indent=2)
            }
        }
    }
    resp = requests.patch(
        f"https://api.github.com/gists/{gist_id}",
        headers=headers,
        json=body,
        timeout=6,
    )
    resp.raise_for_status()


# --- 学習履歴（復習チェック・正答履歴・最後に開いた位置）の読み書き ---
def load_progress():
    token, gist_id = get_gist_config()
    if token and gist_id:
        try:
            data = _load_from_gist(token, gist_id)
            st.session_state.sync_status = "☁️ GitHub Gist 同期中"
            st.session_state.sync_error = ""
            return _parse_progress_dict(data)
        except Exception as e:
            st.session_state.sync_status = "⚠️ Gist 読込エラー（ローカル使用）"
            st.session_state.sync_error = str(e)
    else:
        st.session_state.sync_status = "💾 ローカル保存モード"
        st.session_state.sync_error = ""

    if os.path.exists(PROGRESS_FILE):
        try:
            with open(PROGRESS_FILE, "r", encoding="utf-8") as f:
                return _parse_progress_dict(json.load(f))
        except Exception:
            pass
    return _parse_progress_dict({})


def build_progress_payload():
    return {
        "review_marks": sorted(list(st.session_state.review_marks)),
        "solved_ids": sorted(list(st.session_state.solved_ids)),
        "last_chapter": st.session_state.get("last_chapter"),
        "last_q_id": st.session_state.get("last_q_id"),
    }


def save_progress(last_chapter=None, last_q_id=None):
    if last_chapter is not None:
        st.session_state.last_chapter = last_chapter
    if last_q_id is not None:
        st.session_state.last_q_id = last_q_id

    payload = build_progress_payload()

    # ローカルにも念のため保存
    try:
        with open(PROGRESS_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    # Secrets が設定されていれば GitHub Gist へ自動保存
    token, gist_id = get_gist_config()
    if token and gist_id:
        try:
            _save_to_gist(token, gist_id, payload)
            st.session_state.sync_status = "☁️ GitHub Gist 同期中"
            st.session_state.sync_error = ""
        except Exception as e:
            st.session_state.sync_status = "⚠️ Gist 保存エラー"
            st.session_state.sync_error = str(e)


def get_query_param_q():
    """URLクエリパラメータ ?q=... を安全に取得する（Streamlitバージョン差対応）"""
    try:
        if hasattr(st, "query_params"):
            val = st.query_params.get("q")
            if isinstance(val, list):
                return val[0] if val else None
            return val
    except Exception:
        pass
    return None


def set_query_param_q(q_id):
    """現在開いている問題IDをURLクエリパラメータに同期する"""
    try:
        if hasattr(st, "query_params") and q_id:
            if st.query_params.get("q") != q_id:
                st.query_params["q"] = q_id
    except Exception:
        pass


# --- 問題データの読み込み（questions/*.json を自動集約） ---
@st.cache_data
def load_all_chapters():
    chapters = {}
    if not os.path.exists(QUESTIONS_DIR):
        return chapters
    json_files = sorted(glob.glob(os.path.join(QUESTIONS_DIR, "*.json")))
    for path in json_files:
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = json.load(f)
                if isinstance(content, dict) and "chapter" in content and "questions" in content:
                    chapters[content["chapter"]] = content["questions"]
                elif isinstance(content, dict):
                    for k, v in content.items():
                        chapters[k] = v
        except Exception as e:
            st.error(f"読み込みエラー ({path}): {e}")
    return chapters


def find_chapter_by_qid(chapters_data, target_qid):
    if not target_qid:
        return None
    for ch_name, qs in chapters_data.items():
        for q in qs:
            if q.get("id") == target_qid:
                return ch_name
    return None


def importance_stars(level: int) -> str:
    level = max(1, min(3, int(level)))
    return "★" * level + "☆" * (3 - level)


chapters_data = load_all_chapters()

if not chapters_data:
    st.error(
        f"`{QUESTIONS_DIR}/` フォルダに問題JSONファイルが見つかりません。\n\n"
        f"`{QUESTIONS_DIR}/00_basics.json` などを配置してから再読み込みしてください。"
    )
    st.stop()

chapter_names = list(chapters_data.keys())

# --- セッション状態初期化（URLパラメータ → Gist/ローカル履歴 の順で前回の位置を復元） ---
if "initialized" not in st.session_state:
    prog = load_progress()
    st.session_state.review_marks = prog["review_marks"]
    st.session_state.solved_ids = prog["solved_ids"]
    st.session_state.last_chapter = prog["last_chapter"]
    st.session_state.last_q_id = prog["last_q_id"]
    st.session_state.graded = {}  # {q_id: "graded" | "revealed"}
    st.session_state.q_index = 0
    st.session_state.last_saved_position = None

    url_qid = get_query_param_q()
    restore_qid = url_qid or prog["last_q_id"]
    restore_chapter = find_chapter_by_qid(chapters_data, restore_qid)
    if not restore_chapter and prog["last_chapter"] in chapter_names:
        restore_chapter = prog["last_chapter"]

    st.session_state.selected_chapter = restore_chapter or chapter_names[0]
    st.session_state.pending_restore_qid = restore_qid
    # 復元直後に無駄な Gist PATCH が走らないよう初期位置を記録
    if restore_chapter and restore_qid:
        st.session_state.last_saved_position = (restore_chapter, restore_qid)
    st.session_state.initialized = True

if "selected_chapter" not in st.session_state or st.session_state.selected_chapter not in chapter_names:
    st.session_state.selected_chapter = chapter_names[0]


def reset_index():
    st.session_state.q_index = 0
    st.session_state.pending_restore_qid = None


def toggle_review(q_id):
    if q_id in st.session_state.review_marks:
        st.session_state.review_marks.remove(q_id)
    else:
        st.session_state.review_marks.add(q_id)
    save_progress()


# --- サイドバー ---
st.sidebar.title("AI実装検定S級 対策")

# 全体進捗サマリー
all_q_flat = [q for qs in chapters_data.values() for q in qs]
total_all = len(all_q_flat)
solved_all = sum(1 for q in all_q_flat if q["id"] in st.session_state.solved_ids)
review_all = sum(1 for q in all_q_flat if q["id"] in st.session_state.review_marks)

st.sidebar.metric("全章の完答数", f"{solved_all} / {total_all} 問")
st.sidebar.progress(solved_all / total_all if total_all else 0.0)
st.sidebar.caption(f"要復習チェック数: {review_all} 問")

# 同期ステータス表示
sync_status = st.session_state.get("sync_status", "💾 ローカル保存モード")
st.sidebar.caption(f"保存先: {sync_status}")
if st.session_state.get("sync_error"):
    st.sidebar.error(f"同期詳細: {st.session_state.sync_error}")

st.sidebar.divider()

# 本番モード切替（デフォルトON）
exam_mode = st.sidebar.toggle(
    "本番モード（ヒント非表示）",
    value=True,
    help="ONにすると採点前のみコード内の # コメント・選択肢の説明・前提ヒントを自動で隠します。採点後は復習用にすべて表示されます。",
)

# フィルタ設定
mode = st.sidebar.radio(
    "表示モード",
    ["すべての問題", "復習チェックのみ", "未完答のみ"],
    on_change=reset_index,
)

fw_filter = st.sidebar.selectbox(
    "フレームワーク絞り込み",
    ["すべて", "Keras", "PyTorch", "共通"],
    on_change=reset_index,
)

imp_filter = st.sidebar.selectbox(
    "重要度絞り込み",
    ["すべて", "★★★ のみ（最優先）", "★★☆ 以上"],
    on_change=reset_index,
)

layout_mode = st.sidebar.selectbox(
    "コードと選択肢の配置",
    ["自動（スマホ縦横は上下／PCは左右）", "常に上下（コードの下に選択肢）", "常に左右（PC向け）"],
)

st.sidebar.divider()

if st.sidebar.button("問題・履歴を再読み込み", use_container_width=True):
    st.cache_data.clear()
    prog = load_progress()
    st.session_state.review_marks = prog["review_marks"]
    st.session_state.solved_ids = prog["solved_ids"]
    st.rerun()

# 念のための手動バックアップダウンロード
st.sidebar.download_button(
    label="履歴をJSONバックアップ",
    data=json.dumps(build_progress_payload(), ensure_ascii=False, indent=2),
    file_name="progress_s_backup.json",
    mime="application/json",
    use_container_width=True,
)

# --- メイン画面 ---
st.title("AI実装検定S級 実装穴埋め対策")

# 上段に「章選択」と「問題選択」を横並びで配置
col_sel1, col_sel2 = st.columns([1.0, 1.6])

with col_sel1:
    selected_chapter = st.selectbox(
        "章を選択",
        chapter_names,
        key="selected_chapter",
        on_change=reset_index,
    )

# 選択された章とサイドバー条件でフィルタリング
raw_questions = chapters_data[selected_chapter]
filtered_questions = []
for q in raw_questions:
    q_id = q["id"]
    if mode == "復習チェックのみ" and q_id not in st.session_state.review_marks:
        continue
    if mode == "未完答のみ" and q_id in st.session_state.solved_ids:
        continue
    if fw_filter != "すべて" and q.get("framework", "共通") != fw_filter:
        continue
    imp = int(q.get("importance", 2))
    if imp_filter == "★★★ のみ（最優先）" and imp < 3:
        continue
    if imp_filter == "★★☆ 以上" and imp < 2:
        continue
    filtered_questions.append(q)

total_q = len(filtered_questions)

# 起動・リロード直後の問題位置復元
if st.session_state.get("pending_restore_qid") and total_q > 0:
    target_qid = st.session_state.pending_restore_qid
    for idx, q in enumerate(filtered_questions):
        if q.get("id") == target_qid:
            st.session_state.q_index = idx
            break
    st.session_state.pending_restore_qid = None

with col_sel2:
    if total_q > 0:
        if st.session_state.q_index >= total_q:
            st.session_state.q_index = total_q - 1
        q_labels = [
            f"{i+1}. [{q.get('framework', '-')}] {q.get('title', q['id'])}"
            + (" ✅" if q["id"] in st.session_state.solved_ids else "")
            for i, q in enumerate(filtered_questions)
        ]
        jump_idx = st.selectbox(
            "問題を選択",
            range(total_q),
            index=st.session_state.q_index,
            format_func=lambda i: q_labels[i],
        )
        if jump_idx != st.session_state.q_index:
            st.session_state.q_index = jump_idx
            st.rerun()
    else:
        st.selectbox("問題を選択", ["該当する問題がありません"], disabled=True)

if total_q == 0:
    st.warning("現在の絞り込み条件に該当する問題がありません。サイドバーの条件を変更してください。")
    st.stop()

current_q = filtered_questions[st.session_state.q_index]
q_id = current_q["id"]
fw = current_q.get("framework", "共通")
imp = int(current_q.get("importance", 2))
is_solved = q_id in st.session_state.solved_ids

# 現在位置を自動保存（リロード・再起動・他端末同期用）
current_pos = (selected_chapter, q_id)
if st.session_state.get("last_saved_position") != current_pos:
    save_progress(last_chapter=selected_chapter, last_q_id=q_id)
    set_query_param_q(q_id)
    st.session_state.last_saved_position = current_pos
else:
    set_query_param_q(q_id)

st.divider()

# 採点状態とヒント非表示フラグの判定
blanks = current_q.get("blanks", [])
q_status = st.session_state.graded.get(q_id)  # None | "graded" | "revealed"
is_locked = q_status is not None
hide_hints = exam_mode and (not is_locked)

# --- ヘッダー（進捗・メタ情報・復習チェック） ---
col_h1, col_h2, col_h3 = st.columns([2.5, 3.5, 2.0])
with col_h1:
    st.markdown(f"**問題 {st.session_state.q_index + 1} / {total_q}**　`{q_id}`")
with col_h2:
    status_badge = "✅ 完答済" if is_solved else "⬜ 未完答"
    mode_badge = "🎯 本番モード" if exam_mode else "📖 学習モード"
    st.markdown(f"**FW:** `{fw}`　|　**重要度:** `{importance_stars(imp)}`　|　{status_badge}　|　{mode_badge}")
with col_h3:
    st.checkbox(
        "復習リストに入れる",
        value=(q_id in st.session_state.review_marks),
        key=f"chk_rev_{q_id}",
        on_change=toggle_review,
        args=(q_id,),
    )

# タイトル・問題文
if current_q.get("title"):
    st.subheader(current_q["title"])

st.info(current_q.get("question", ""))

# 論文・アーキテクチャ前提メモ（本番モードの採点前は非表示、採点後または学習モードでは表示）
if current_q.get("context_note") and (not hide_hints):
    with st.expander("📌 論文・構造の前提ヒントを見る（復習・詰まったとき用）"):
        st.markdown(current_q["context_note"])

# 実装コードと解答欄の配置
has_code = bool(current_q.get("code_snippet"))
if has_code and layout_mode != "常に上下（コードの下に選択肢）":
    col_code, col_ans = st.columns([2.2, 1.0], gap="medium")
else:
    col_code = st.container() if has_code else None
    col_ans = st.container()

if has_code:
    with col_code:
        # 「自動」モードのときのみ、スマホ横画面(<=1024px)で上下配置にするCSSマーカーを付与
        if layout_mode == "自動（スマホ縦横は上下／PCは左右）":
            st.markdown('<span class="code-ans-marker"></span>', unsafe_allow_html=True)
        if hide_hints:
            st.markdown("##### 実装コード（本番モード：コメント非表示）")
            display_code = strip_comments_for_exam(current_q["code_snippet"])
        else:
            code_heading = "##### 実装コード（復習用：コメント表示中）" if exam_mode else "##### 実装コード"
            st.markdown(code_heading)
            display_code = current_q["code_snippet"]
        st.code(display_code, language="python")

# --- 解答入力エリア ---
with col_ans:
    st.markdown("##### 空欄の解答を選択")
    user_answers = {}

    if blanks:
        for idx, b in enumerate(blanks):
            label = b["label"]
            prompt_text = b.get("prompt", f"空欄 {label} に入る記述")
            radio_label = f"**{label}**" if hide_hints else f"**{label}** ：{prompt_text}"
            options = b["options"]
            radio_key = f"ans_{q_id}_{idx}"
            user_answers[idx] = st.radio(
                radio_label,
                options,
                index=None,
                key=radio_key,
                disabled=is_locked,
            )
    else:
        options = current_q.get("options", [])
        user_answers[0] = st.radio(
            "選択肢:",
            options,
            index=None,
            key=f"ans_{q_id}_0",
            disabled=is_locked,
        )

    st.write("")
    if not is_locked:
        c_act1, c_act2 = st.columns(2)
        with c_act1:
            if st.button("採点する", type="primary", use_container_width=True):
                unanswered = [i for i, v in user_answers.items() if v is None]
                if unanswered:
                    st.warning("すべての空欄を選択してから採点してください。")
                else:
                    st.session_state.graded[q_id] = "graded"
                    if blanks:
                        all_correct = all(user_answers[i] == blanks[i]["answer"] for i in range(len(blanks)))
                    else:
                        all_correct = (user_answers[0] == current_q.get("answer"))

                    if all_correct:
                        st.session_state.solved_ids.add(q_id)
                    else:
                        st.session_state.review_marks.add(q_id)
                    save_progress()
                    st.rerun()
        with c_act2:
            if st.button("解説を見る（降参）", use_container_width=True):
                st.session_state.graded[q_id] = "revealed"
                st.session_state.review_marks.add(q_id)
                save_progress()
                st.rerun()
    else:
        if st.button("この問題をやり直す", use_container_width=True):
            st.session_state.graded.pop(q_id, None)
            for idx in range(max(1, len(blanks))):
                rk = f"ans_{q_id}_{idx}"
                if rk in st.session_state:
                    del st.session_state[rk]
            st.rerun()

# --- 採点結果・解説エリア ---
if q_status == "graded":
    st.divider()
    if blanks:
        correct_count = 0
        for idx, b in enumerate(blanks):
            u_ans = st.session_state.get(f"ans_{q_id}_{idx}")
            if u_ans == b["answer"]:
                correct_count += 1

        if correct_count == len(blanks):
            st.success(f"🎉 全問正解！（{correct_count} / {len(blanks)}）")
            if q_id in st.session_state.review_marks:
                if st.button("復習リストから外す"):
                    st.session_state.review_marks.remove(q_id)
                    save_progress()
                    st.rerun()
        else:
            st.error(f"❌ 結果：{correct_count} / {len(blanks)} 正解（復習リストに自動登録しました）")

        for idx, b in enumerate(blanks):
            u_ans = st.session_state.get(f"ans_{q_id}_{idx}")
            c_ans = b["answer"]
            if u_ans == c_ans:
                st.markdown(f"✅ **{b['label']} 正解**：`{c_ans}`")
            else:
                st.markdown(f"❌ **{b['label']} 不正解**：あなたの解答 `{u_ans}` → 正解 **`{c_ans}`**")
            if b.get("explanation"):
                st.caption(b["explanation"])
    else:
        u_ans = st.session_state.get(f"ans_{q_id}_0")
        c_ans = current_q.get("answer")
        if u_ans == c_ans:
            st.success(f"🎉 正解！ `{c_ans}`")
        else:
            st.error(f"❌ 不正解：あなたの解答 `{u_ans}` → 正解 `{c_ans}`")

    if current_q.get("overall_explanation"):
        st.info(f"**【全体解説・S級での狙われ方】**\n\n{current_q['overall_explanation']}")

elif q_status == "revealed":
    st.divider()
    st.warning("📖 解答・解説を表示しました（復習リストに自動登録しました）")
    if blanks:
        for idx, b in enumerate(blanks):
            c_ans = b["answer"]
            st.markdown(f"💡 **{b['label']} 正解**：**`{c_ans}`**")
            if b.get("explanation"):
                st.caption(b["explanation"])
    else:
        c_ans = current_q.get("answer")
        st.markdown(f"💡 **正解**：**`{c_ans}`**")

    if current_q.get("overall_explanation"):
        st.info(f"**【全体解説・S級での狙われ方】**\n\n{current_q['overall_explanation']}")

# --- 下部ナビゲーション（前後移動のみ） ---
st.divider()
col_n1, col_n2, col_n3 = st.columns([1, 2, 1])
with col_n1:
    if st.button("◀ 前の問題へ", disabled=(st.session_state.q_index == 0), use_container_width=True):
        st.session_state.q_index -= 1
        st.rerun()
with col_n3:
    if st.button("次の問題へ ▶", disabled=(st.session_state.q_index == total_q - 1), use_container_width=True):
        st.session_state.q_index += 1
        st.rerun()
