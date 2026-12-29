"""
Service sinh bài trắc nghiệm (Quiz) AI kết hợp fallback bám sát tài liệu gốc (từ vựng & văn bản).
"""
import json
import logging
import re
import time
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional

from starlette.concurrency import run_in_threadpool

from app.config import DEFAULT_LLM_MODEL, OLLAMA_TIMEOUT
from app.services.study.common import (
    _call_ollama_chat,
    _ensure_ollama_chat_model,
    _extract_prose_statements,
    _get_study_runtime_budget,
    _make_citation_from_ref,
    _parse_json_response,
    _pick_distinct_distractors,
    _resolve_facade_attr,
    _resolve_question_citation,
    _salvage_json_objects,
)
from app.services.study.context import (
    _get_document_context_items,
    _is_generic_focus_prompt,
)
from app.services.study.vocab_parser import _extract_vocab_entries

logger = logging.getLogger(__name__)

_ABSTENTION_OPTION_RE = re.compile(
    r"(?i)(?:không\s+(?:có|được\s+đề\s+cập|đề\s+cập)|chưa\s+được\s+đề\s+cập)"
    r".{0,80}(?:tài\s+liệu|đoạn\s+(?:này|nguồn)|nguồn)|"
    r"(?:tài\s+liệu|đoạn\s+(?:này|nguồn)|nguồn)"
    r".{0,80}(?:không\s+(?:có|được\s+đề\s+cập|đề\s+cập)|chưa\s+được\s+đề\s+cập)"
)


def _has_abstention_option(options: List[str]) -> bool:
    """Nhận diện phương án kiểu từ chối thay vì một đáp án trắc nghiệm thực sự."""
    return any(_ABSTENTION_OPTION_RE.search(option) for option in options)


def _salvage_json_question_dicts(raw_text: str) -> List[Dict[str, Any]]:
    """Cứu dữ liệu các object câu hỏi hoàn chỉnh ngay cả khi chuỗi JSON bị cắt cụt ở cuối."""
    return _salvage_json_objects(
        raw_text,
        lambda obj: any(k in obj for k in ("prompt", "question", "cau_hoi", "text", "title"))
        and any(k in obj for k in ("options", "choices", "answers", "lua_chon", "A")),
    )


def _resolve_answer_index(raw_q: Dict[str, Any], options: List[str]) -> int:
    """Chuẩn hoá chỉ số đáp án đúng từ nhiều định dạng trả về khác nhau của LLM."""
    if not options:
        return 0

    letter_map = {"A": 0, "B": 1, "C": 2, "D": 3}

    for key in ("answerIndex", "answer_index", "correctIndex", "correct_index"):
        val = raw_q.get(key)
        if val is not None:
            if isinstance(val, int) and 0 <= val < len(options):
                return val
            val_str = str(val).strip().upper()
            if val_str in letter_map and letter_map[val_str] < len(options):
                return letter_map[val_str]
            try:
                num = int(val_str)
                if 0 <= num < len(options):
                    return num
            except ValueError:
                pass

    for key in ("answer", "correctAnswer", "correct_answer", "dap_an"):
        ans_val = raw_q.get(key)
        if ans_val is None:
            continue
        ans_str = str(ans_val).strip()
        if not ans_str:
            continue
        upper = ans_str.upper()
        if upper in letter_map and letter_map[upper] < len(options):
            return letter_map[upper]
        for idx, opt in enumerate(options):
            opt_clean = opt.strip()
            if opt_clean.lower() == ans_str.lower():
                return idx
        for idx, opt in enumerate(options):
            if ans_str.lower() in opt.lower() or opt.lower() in ans_str.lower():
                return idx

    return 0


def _extract_and_normalize_llm_questions(
    raw_res: str,
    source_refs: List[Dict[str, Any]],
    vocab_entries: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Phân tích và lọc danh sách câu hỏi hợp lệ, bám sát tài liệu từ phản hồi JSON của LLM."""
    raw_items: List[Any] = []
    try:
        data = _parse_json_response(raw_res)
        if isinstance(data, list):
            raw_items = data
        elif isinstance(data, dict):
            for k in ("questions", "quiz", "quizQuestions", "quiz_questions", "data", "items", "cau_hoi"):
                if isinstance(data.get(k), list):
                    raw_items = data[k]
                    break
            if not raw_items:
                for v in data.values():
                    if isinstance(v, list) and v and isinstance(v[0], dict):
                        raw_items = v
                        break
            if not raw_items and any(k in data for k in ("prompt", "question", "cau_hoi")):
                raw_items = [data]
    except Exception:
        raw_items = []

    if not raw_items:
        raw_items = _salvage_json_question_dicts(raw_res)

    is_vocab_doc = len(vocab_entries) >= 8
    vocab_known_tokens: set[str] = set()
    if is_vocab_doc:
        for ve in vocab_entries:
            vocab_known_tokens.add(ve["term"].lower())
            vocab_known_tokens.add(ve["reading"].lower())
            vocab_known_tokens.add(ve["meaning"].lower())

    valid_questions: List[Dict[str, Any]] = []
    seen_prompts: set[str] = set()

    for q in raw_items:
        if not isinstance(q, dict):
            continue
        prompt_raw = (
            q.get("prompt")
            or q.get("question")
            or q.get("cau_hoi")
            or q.get("text")
            or q.get("title")
        )
        if not prompt_raw:
            continue
        prompt_str = str(prompt_raw).strip()
        if len(prompt_str) < 8:
            continue
        prompt_key = prompt_str.lower()
        if prompt_key in seen_prompts:
            continue

        # Loại bỏ các câu hỏi lạc đề về hệ thống RAG hoặc câu hỏi tiếng Anh hỏi số dòng bảng
        if re.search(r"(?i)\b(?:number of entries|provided data|hybrid rag|sparse retrieval|bm25|reciprocal rank)\b", prompt_str):
            if not any("hybrid rag" in (r.get("_search_text") or "") for r in source_refs):
                continue

        raw_opts = q.get("options") or q.get("choices") or q.get("answers") or q.get("lua_chon")
        if not isinstance(raw_opts, list) and all(k in q for k in ("A", "B", "C", "D")):
            raw_opts = [q["A"], q["B"], q["C"], q["D"]]
        if not isinstance(raw_opts, list):
            continue

        cleaned_opts: List[str] = []
        for opt in raw_opts:
            opt_s = re.sub(r"^[A-Da-d][\.\)\:\-]\s*", "", str(opt or "").strip()).strip()
            if opt_s and opt_s not in cleaned_opts:
                cleaned_opts.append(opt_s)
        options = cleaned_opts[:4]
        if len(options) < 2:
            continue

        # Một số model đưa lựa chọn kiểu "Không có trong tài liệu" vào đề.
        # Bỏ cả câu để bộ fallback sinh lại câu có các phương án trả lời thực sự.
        if _has_abstention_option(options):
            continue

        ans_idx = _resolve_answer_index(q, options)

        if is_vocab_doc:
            # Với tài liệu bảng từ vựng, đảm bảo câu hỏi tiếng Việt và chứa từ/nghĩa thực trong tài liệu
            if not re.search(
                r"[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđ]",
                prompt_str.lower(),
            ):
                continue
            combined_q = f"{prompt_str} {options[ans_idx]}".lower()
            if not any(tok in combined_q for tok in vocab_known_tokens if len(tok) >= 1):
                continue

        seen_prompts.add(prompt_key)
        explanation = str(
            q.get("explanation")
            or q.get("giai_thich")
            or q.get("reason")
            or "Theo nội dung kiến thức trong tài liệu nguồn."
        ).strip()

        item_q: Dict[str, Any] = {
            "id": f"ai-q-{len(valid_questions) + 1}",
            "prompt": prompt_str,
            "options": options,
            "answerIndex": ans_idx,
            "explanation": explanation,
        }
        citation = _resolve_question_citation(
            {
                "prompt": prompt_str,
                "explanation": explanation,
                "sourceIndex": q.get("sourceIndex") or q.get("source_index"),
            },
            source_refs,
        )
        if citation:
            item_q["citation"] = citation
        valid_questions.append(item_q)

    return valid_questions


def _build_vocab_grounded_questions(
    vocab_entries: List[Dict[str, Any]],
    needed: int,
    existing_prompts: set[str],
    semantic_focus: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Tạo câu hỏi trắc nghiệm từ vựng chuẩn xác 100% từ bảng từ vựng trong tài liệu nguồn."""
    if len(vocab_entries) < 4 or needed <= 0:
        return []

    ordered_entries = list(vocab_entries)
    if semantic_focus:
        focus_l = semantic_focus.lower()
        prioritized = [
            e
            for e in ordered_entries
            if focus_l in e["term"].lower()
            or focus_l in e["reading"].lower()
            or focus_l in e["meaning"].lower()
        ]
        others = [e for e in ordered_entries if e not in prioritized]
        ordered_entries = prioritized + others

    # Lấy mẫu trải đều trên toàn bộ danh sách từ vựng để đề thi đa dạng
    total_entries = len(ordered_entries)
    sampled_entries: List[Dict[str, Any]] = []
    used_indices: set[int] = set()
    sample_target = min(total_entries, max(needed * 2, 12))
    step = total_entries / max(1, sample_target)
    for i in range(sample_target):
        idx = min(total_entries - 1, int(i * step))
        if idx not in used_indices:
            used_indices.add(idx)
            sampled_entries.append(ordered_entries[idx])
    for idx, entry in enumerate(ordered_entries):
        if idx not in used_indices:
            sampled_entries.append(entry)

    meanings_pool = list(dict.fromkeys([e["meaning"] for e in ordered_entries if e["meaning"]]))
    terms_pool = list(
        dict.fromkeys(
            [
                f"{e['term']} ({e['reading']})" if e["term"] != e["reading"] else e["term"]
                for e in ordered_entries
            ]
        )
    )
    readings_pool = list(
        dict.fromkeys([e["reading"] for e in ordered_entries if e["term"] != e["reading"] and e["reading"]])
    )

    generated: List[Dict[str, Any]] = []
    for idx, entry in enumerate(sampled_entries):
        if len(generated) >= needed:
            break
        term = entry["term"]
        reading = entry["reading"]
        meaning = entry["meaning"]
        ref = entry["ref"]
        doc_name = ref.get("documentName") or "Tài liệu từ vựng"
        page_num = ref.get("pageNumber") or 1

        has_distinct_reading = term != reading and len(readings_pool) >= 4
        q_mode = idx % (3 if has_distinct_reading else 2)

        if q_mode == 0:
            display_word = f"「{term}」 ({reading})" if term != reading else f"「{term}」"
            prompt = f"Trong tài liệu từ vựng, từ {display_word} có nghĩa tiếng Việt là gì?"
            correct_opt = meaning
            distractors = _pick_distinct_distractors(meanings_pool, correct_opt, 3, idx * 5 + 3)
            explanation = (
                f"Theo bảng từ vựng trong {doc_name} (Trang {page_num}), "
                f"từ {display_word} có nghĩa là \"{meaning}\"."
            )
        elif q_mode == 1:
            prompt = f"Từ vựng nào trong tài liệu mang nghĩa là \"{meaning}\"?"
            correct_opt = f"{term} ({reading})" if term != reading else term
            distractors = _pick_distinct_distractors(terms_pool, correct_opt, 3, idx * 5 + 5)
            explanation = (
                f"Theo {doc_name} (Trang {page_num}), nghĩa \"{meaning}\" "
                f"tương ứng với từ 「{term}」 ({reading})."
            )
        else:
            prompt = f"Cách đọc Hiragana đúng của từ 「{term}」 (nghĩa: \"{meaning}\") trong tài liệu là gì?"
            correct_opt = reading
            distractors = _pick_distinct_distractors(readings_pool, correct_opt, 3, idx * 5 + 7)
            explanation = (
                f"Theo bảng từ vựng trong {doc_name} (Trang {page_num}), "
                f"từ 「{term}」 (nghĩa: \"{meaning}\") được đọc là 「{reading}」."
            )

        if prompt.lower() in existing_prompts or len(distractors) < 3:
            continue

        ans_idx = (len(existing_prompts) + len(generated) * 3 + 1) % 4
        options = list(distractors[:3])
        options.insert(ans_idx, correct_opt)

        existing_prompts.add(prompt.lower())
        generated.append(
            {
                "id": f"ai-q-vocab-{len(generated) + 1}",
                "prompt": prompt,
                "options": options,
                "answerIndex": ans_idx,
                "explanation": explanation,
                "citation": _make_citation_from_ref(ref),
            }
        )

    return generated


def _build_prose_grounded_questions(
    source_refs: List[Dict[str, Any]],
    needed: int,
    existing_prompts: set[str],
) -> List[Dict[str, Any]]:
    """Tạo câu hỏi trắc nghiệm bám sát các mệnh đề thực tế trong tài liệu văn bản khi cần bổ sung đủ số câu."""
    if not source_refs or needed <= 0:
        return []

    statements = _extract_prose_statements(source_refs)
    if len(statements) < 2:
        return []

    fallback_distractors = [
        "Đoạn tài liệu khẳng định kết quả ngược lại với nhận định này.",
        "Tài liệu quy nguyên nhân chính cho một yếu tố khác.",
        "Nhận định này đảo ngược mối quan hệ giữa các ý trong tài liệu.",
    ]

    generated: List[Dict[str, Any]] = []
    total_stmts = len(statements)
    for i in range(needed * 2):
        if len(generated) >= needed:
            break
        stmt, ref = statements[(i * max(1, total_stmts // max(1, needed))) % total_stmts]
        doc_name = ref.get("documentName") or "Tài liệu"
        page_num = ref.get("pageNumber") or 1

        prompt = (
            f"Theo nội dung tài liệu \"{doc_name}\" (Trang {page_num} - Đoạn #{(ref.get('chunkIndex') or 0) + 1}), "
            f"nhận định hay thông tin nào sau đây được nêu chính xác?"
        )
        if prompt.lower() in existing_prompts:
            prompt = (
                f"Trong tài liệu \"{doc_name}\" (Trang {page_num}), "
                f"chi tiết nào dưới đây phản ánh đúng nội dung bài học (câu #{len(generated) + 1})?"
            )
        if prompt.lower() in existing_prompts:
            continue

        other_pool = fallback_distractors
        distractors = _pick_distinct_distractors(other_pool, stmt, 3, i * 3 + 1)
        if len(distractors) < 3:
            continue

        ans_idx = (len(existing_prompts) + len(generated) + 1) % 4
        options = list(distractors[:3])
        options.insert(ans_idx, stmt)

        existing_prompts.add(prompt.lower())
        generated.append(
            {
                "id": f"ai-q-doc-{len(generated) + 1}",
                "prompt": prompt,
                "options": options,
                "answerIndex": ans_idx,
                "explanation": f"Theo nội dung gốc tại {doc_name} (Trang {page_num}): \"{stmt}\".",
                "citation": _make_citation_from_ref(ref),
            }
        )

    return generated


def _format_quiz_source_slice(refs_slice: List[Dict[str, Any]], char_limit: int) -> str:
    """Định dạng lát cắt nguồn gọn cho từng lô Quiz để giảm thời gian prompt-eval trên model 3B."""
    parts: List[str] = []
    used = 0
    for ref in refs_slice:
        raw = str(ref.get("_raw_text") or ref.get("snippet") or "").strip()
        if not raw:
            continue
        ref_idx = ref.get("ref_index", 1)
        doc_name = ref.get("documentName") or "Tài liệu"
        page_num = ref.get("pageNumber") or 1
        block = f"[Nguồn {ref_idx} · {doc_name} - Tr.{page_num}]:\n{raw}"
        rem = char_limit - used
        if rem <= 100:
            break
        if len(block) > rem:
            block = block[:rem].rstrip()
        parts.append(block)
        used += len(block) + 2
    return "\n\n".join(parts)


async def _iter_ai_quiz_events(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    difficulty: str = "medium",
    question_count: int = 5,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> AsyncIterator[Dict[str, Any]]:
    """
    Sinh Quiz theo từng micro-batch gọn nhẹ (tối ưu prompt & token budget cho model 3B)
    và phát sự kiện tiến độ + từng lô câu hỏi ngay khi hoàn thành.
    """
    if is_disconnected and await is_disconnected():
        return

    count = min(max(question_count, 1), 20)
    budget = _get_study_runtime_budget()
    is_eco = budget["profile_id"] == "eco"

    yield {
        "type": "progress",
        "stage": "preparing",
        "label": "Đang trích xuất ngữ cảnh tài liệu nguồn...",
        "completed": 0,
        "total": count,
    }

    max_chunks = min(18, max(8, count + 3))
    max_chars = 3600 if is_eco else 4800
    context_fn = _resolve_facade_attr("_get_document_context_items", _get_document_context_items)
    context, source_refs = await run_in_threadpool(
        context_fn,
        workspace_id,
        document_id,
        document_ids,
        max_chunks,
        max_chars,
        focus_prompt,
        True,
    )
    if is_disconnected and await is_disconnected():
        return
    if not context:
        yield {
            "type": "done",
            "title": "Quiz trắc nghiệm",
            "difficulty": difficulty,
            "questions": [],
            "error": "Chưa có nội dung tài liệu để tạo câu hỏi trắc nghiệm.",
            "is_mock": False,
        }
        return

    ensure_fn = _resolve_facade_attr("_ensure_ollama_chat_model", _ensure_ollama_chat_model)
    chosen_model, model_error = await ensure_fn(model)
    if is_disconnected and await is_disconnected():
        return
    if model_error or not chosen_model:
        yield {
            "type": "error",
            "title": "Quiz trắc nghiệm",
            "difficulty": difficulty,
            "questions": [],
            "error": model_error or "Ollama chưa được khởi động.",
            "is_mock": True,
        }
        return

    clean_focus = (focus_prompt or "").strip()
    semantic_focus = clean_focus if clean_focus and not _is_generic_focus_prompt(clean_focus) else None
    primary_doc_name = source_refs[0]["documentName"] if source_refs else "Tài liệu học tập"
    title_topic = clean_focus[:48] if clean_focus else primary_doc_name[:48]
    quiz_title = f"Quiz · {title_topic}"

    yield {
        "type": "meta",
        "title": quiz_title,
        "difficulty": difficulty,
        "total": count,
        "is_mock": False,
    }

    vocab_entries = _extract_vocab_entries(source_refs)
    total_raw_chars = sum(len(str(r.get("_raw_text") or "")) for r in source_refs)

    batch_contexts: List[tuple[int, str]] = []
    if len(vocab_entries) >= 8:
        sampled_vocab_lines: List[str] = []
        step = max(1, len(vocab_entries) // 12)
        for idx in range(0, len(vocab_entries), step):
            ve = vocab_entries[idx]
            ref_idx = ve["ref"].get("ref_index", 1)
            sampled_vocab_lines.append(
                f"[Nguồn {ref_idx}] {ve['term']} ({ve['reading']}): {ve['meaning']}"
            )
            if len(sampled_vocab_lines) >= 12:
                break
        batch_contexts.append((min(count, 3), "\n".join(sampled_vocab_lines)))
    else:
        llm_total = min(count, 5 if is_eco else 6)
        if total_raw_chars < 220 or llm_total <= 3:
            batch_sizes = [llm_total]
        elif llm_total <= 5:
            batch_sizes = [3, llm_total - 3]
        else:
            batch_sizes = [3, 3]
        per_batch_chars = 1050 if is_eco else 1350
        n_batches = len(batch_sizes)
        for b_idx, ask_n in enumerate(batch_sizes):
            if ask_n <= 0:
                continue
            if len(source_refs) >= n_batches:
                chunk_start = (b_idx * len(source_refs)) // n_batches
                chunk_end = max(chunk_start + 1, ((b_idx + 1) * len(source_refs)) // n_batches)
                refs_slice = source_refs[chunk_start:chunk_end]
            else:
                refs_slice = source_refs
            slice_text = _format_quiz_source_slice(refs_slice, per_batch_chars) or context[:per_batch_chars]
            batch_contexts.append((ask_n, slice_text))

    valid_questions: List[Dict[str, Any]] = []
    seen_prompts: set[str] = set()
    llm_error: Optional[Exception] = None
    total_budget_sec = min(OLLAMA_TIMEOUT, 45.0 if is_eco else 60.0)
    deadline = time.monotonic() + total_budget_sec

    call_fn = _resolve_facade_attr("_call_ollama_chat", _call_ollama_chat)
    for b_idx, (ask_n, slice_context) in enumerate(batch_contexts):
        if is_disconnected and await is_disconnected():
            return
        if len(valid_questions) >= count:
            break
        remaining_time = deadline - time.monotonic()
        if b_idx > 0 and remaining_time < 8.0:
            break

        yield {
            "type": "progress",
            "stage": "generating",
            "label": f"Đang sinh lô câu hỏi {b_idx + 1}/{len(batch_contexts)} bằng {chosen_model}...",
            "completed": len(valid_questions),
            "total": count,
        }

        per_call_timeout = min(OLLAMA_TIMEOUT, max(15.0, min(remaining_time, 22.0 if is_eco else 28.0)))
        predict_tokens = min(460, max(240, ask_n * 140))

        system_prompt = (
            "Soạn trắc nghiệm tiếng Việt 4 lựa chọn bám sát NGUỒN ([Nguồn N]). "
            "Không hỏi ngoài tài liệu, không dùng tiếng Anh. "
            "Mỗi lựa chọn phải là phương án cụ thể; KHÔNG dùng 'Không có trong tài liệu', "
            "'Không được đề cập' hoặc 'Không biết'. "
            'Trả về DUY NHẤT JSON: {"questions":[{"prompt":"...","options":["A","B","C","D"],"answerIndex":0,"explanation":"Ngắn gọn 1 câu <= 20 từ","sourceIndex":1}]}\n'
            f"Tạo đúng {ask_n} câu khác nhau (answerIndex 0-3, độ khó {difficulty})."
        )
        user_prompt = f"NGUỒN:\n{slice_context}\n"
        if semantic_focus:
            user_prompt += f"TRỌNG TÂM: {semantic_focus}\n"
        if valid_questions:
            prev_brief = "; ".join(q["prompt"][:60] for q in valid_questions[-4:])
            user_prompt += f"TRÁNH TRÙNG: {prev_brief}\n"
        user_prompt += f"JSON {ask_n} câu:"

        try:
            call_kwargs: Dict[str, Any] = {
                "model": chosen_model,
                "json_mode": True,
                "timeout_sec": per_call_timeout,
                "num_predict": predict_tokens,
            }
            if call_fn is _call_ollama_chat:
                call_kwargs["stream_salvage"] = True
                call_kwargs["is_disconnected"] = is_disconnected
            raw_res = await call_fn(system_prompt, user_prompt, **call_kwargs)
            if is_disconnected and await is_disconnected():
                return
            batch_qs = _extract_and_normalize_llm_questions(raw_res, source_refs, vocab_entries)
            new_qs: List[Dict[str, Any]] = []
            for q in batch_qs:
                p_key = str(q.get("prompt") or "").strip().lower()
                if not p_key or p_key in seen_prompts:
                    continue
                seen_prompts.add(p_key)
                q["id"] = f"ai-q-{len(valid_questions) + 1}"
                valid_questions.append(q)
                new_qs.append(q)
            if new_qs:
                yield {
                    "type": "batch",
                    "questions": new_qs,
                    "completed": min(count, len(valid_questions)),
                    "total": count,
                }
        except Exception as exc:
            llm_error = exc
            logger.warning(
                "LLM sinh Quiz lô %d/%d gặp lỗi hoặc quá thời gian: %s",
                b_idx + 1,
                len(batch_contexts),
                exc,
            )

    needed = count - len(valid_questions)
    if needed > 0:
        yield {
            "type": "progress",
            "stage": "finalizing",
            "label": f"Đang hoàn thiện {needed} câu hỏi bám sát tài liệu gốc...",
            "completed": len(valid_questions),
            "total": count,
        }
        existing_prompts = {q["prompt"].lower() for q in valid_questions}
        topup_batch: List[Dict[str, Any]] = []
        if len(vocab_entries) >= 4:
            vocab_topup = _build_vocab_grounded_questions(
                vocab_entries,
                needed=needed,
                existing_prompts=existing_prompts,
                semantic_focus=semantic_focus,
            )
            valid_questions.extend(vocab_topup)
            topup_batch.extend(vocab_topup)

        needed = count - len(valid_questions)
        if needed > 0 and (total_raw_chars >= 160 or not valid_questions):
            prose_topup = _build_prose_grounded_questions(
                source_refs,
                needed=needed,
                existing_prompts=existing_prompts,
            )
            valid_questions.extend(prose_topup)
            topup_batch.extend(prose_topup)

        if topup_batch:
            yield {
                "type": "batch",
                "questions": topup_batch,
                "completed": min(count, len(valid_questions)),
                "total": count,
            }

    if not valid_questions and llm_error is not None:
        logger.exception("Lỗi khi sinh Quiz bằng AI: %s", llm_error)
        yield {
            "type": "error",
            "title": "Quiz trắc nghiệm",
            "difficulty": difficulty,
            "questions": [],
            "error": f"Không thể sinh câu hỏi: {str(llm_error)}",
            "is_mock": True,
        }
        return

    final_questions = valid_questions[:count]
    for idx, q in enumerate(final_questions):
        q["id"] = f"ai-q-{idx + 1}"

    yield {
        "type": "done",
        "title": quiz_title,
        "questions": final_questions,
        "difficulty": difficulty,
        "is_mock": False,
    }


async def stream_ai_quiz(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    difficulty: str = "medium",
    question_count: int = 5,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> AsyncIterator[str]:
    """Stream tiến độ và từng lô câu hỏi Quiz theo thời gian thực qua SSE."""
    async for evt in _iter_ai_quiz_events(
        workspace_id=workspace_id,
        document_id=document_id,
        document_ids=document_ids,
        difficulty=difficulty,
        question_count=question_count,
        focus_prompt=focus_prompt,
        model=model,
        is_disconnected=is_disconnected,
    ):
        if is_disconnected and await is_disconnected():
            return
        yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"


async def generate_ai_quiz(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    difficulty: str = "medium",
    question_count: int = 5,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
) -> Dict[str, Any]:
    """
    Sinh danh sách câu hỏi trắc nghiệm kiểm tra kiến thức dựa trên nội dung tài liệu kèm citation.
    Đảm bảo trả về đúng số lượng câu hỏi (question_count) và bám sát 100% phạm vi tài liệu đã chọn.
    """
    final_result: Dict[str, Any] = {
        "title": "Quiz trắc nghiệm",
        "questions": [],
        "difficulty": difficulty,
        "is_mock": False,
    }
    async for evt in _iter_ai_quiz_events(
        workspace_id=workspace_id,
        document_id=document_id,
        document_ids=document_ids,
        difficulty=difficulty,
        question_count=question_count,
        focus_prompt=focus_prompt,
        model=model,
    ):
        if evt.get("type") in ("done", "error"):
            final_result = {k: v for k, v in evt.items() if k != "type"}
    return final_result
