import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "quiz_helpers", Path(__file__).with_name("test_quiz.py")
)
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)
h = q.h
client = q.client
app = q.app
static = q.static
create_library = q.create_library

BASE = "/api/v1/questions"
MISSING = {"code": 2004, "message": "资源不存在", "data": None}


def single_body(kb_id, stem="检索增强生成第一步是什么？", **overrides):
    body = {
        "kb_id": kb_id,
        "type": "single",
        "stem": stem,
        "options": [
            {"key": "A", "text": "直接编造回答"},
            {"key": "B", "text": "先取回相关片段"},
            {"key": "C", "text": "复制全部资料"},
            {"key": "D", "text": "跳过原文"},
        ],
        "answer": "B",
        "explanation": "正确答案是B，先取回相关片段再组织回答。",
        "difficulty": 2,
        "tags": ["检索", "RAG"],
    }
    body.update(overrides)
    return body


def login(opened, username="admin", password="password1"):
    opened.cookies.clear()
    response = opened.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return h.guard(opened)


def test_question_crud_filters_search_pagination_tags_and_validation(client):
    kb = create_library(client, "题库库")
    kb2 = create_library(client, "第二题库库")
    created = client.post(BASE, json=single_body(kb["id"]))
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["id"] and data["owner_id"]
    assert data["origin"] == "manual"
    assert data["kb_ids"] == [kb["id"]] and data["kb_id"] == kb["id"]
    assert data["tags"] == ["检索", "RAG"]
    assert data["options"][1] == {"key": "B", "text": "先取回相关片段"}
    assert data["answer"] == "B" and data["rubric"] == [] and data["source_refs"] == []

    short = client.post(BASE, json={
        "kb_id": kb["id"], "type": "short", "stem": "简述为什么不能编造回答。",
        "answer": "回答需要资料依据。", "rubric": ["提到依据", "提到不编造", "提到说明没找到"],
        "difficulty": 3, "tags": ["表达"],
    })
    assert short.status_code == 200, short.text
    assert short.json()["data"]["rubric"] == ["提到依据", "提到不编造", "提到说明没找到"]

    judge_body = {
        "kb_id": kb2["id"], "type": "judge", "stem": "没有依据时应说明没有找到。",
        "options": [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}],
        "answer": "正确", "difficulty": 4,
    }
    judge = client.post(BASE, json=judge_body)
    assert judge.status_code == 200, judge.text
    judge_id = judge.json()["data"]["id"]
    assert judge.json()["data"]["tags"] == []
    assert judge.json()["data"]["options"] == [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}]

    for body, message in (
        (single_body(kb["id"], type="essay"), "题型"),
        (single_body(kb["id"], stem="   "), "题干"),
        (single_body(kb["id"], options=[{"key": "A", "text": "只有一个"}]), "选项"),
        (single_body(kb["id"], answer="Z"), "答案"),
        (single_body(kb["id"], difficulty=6), "难度"),
        (single_body(kb["id"], difficulty="2"), "难度"),
        (single_body(kb["id"], tags="标签"), "标签"),
        (single_body(kb["id"], tags=[""]), "标签"),
        ({"kb_id": kb["id"], "type": "short", "stem": "无要点", "answer": "答案", "rubric": []}, "评分要点"),
        ({"type": "single", "stem": "无库", "options": single_body("x")["options"], "answer": "A"}, "知识库"),
    ):
        refused = client.post(BASE, json=body)
        assert refused.status_code == 422, (body, refused.text)
        assert message in refused.json()["message"]
    missing_kb = client.post(BASE, json=single_body("missing-kb"))
    assert missing_kb.status_code == 404, missing_kb.text
    assert missing_kb.json() == MISSING

    all_rows = client.get(BASE, params={"page_size": 100}).json()["data"]
    assert all_rows["total"] == 3
    assert client.get(BASE, params={"kb_id": kb["id"]}).json()["data"]["total"] == 2
    assert client.get(BASE, params={"type": "judge"}).json()["data"]["items"][0]["id"] == judge_id
    assert client.get(BASE, params={"difficulty": 4}).json()["data"]["total"] == 1
    assert client.get(BASE, params={"origin": "manual"}).json()["data"]["total"] == 3
    assert client.get(BASE, params={"q": "没有依据"}).json()["data"]["total"] == 1
    assert client.get(BASE, params={"q": "简述  为什么"}).json()["data"]["total"] == 1
    for bad in ({"type": "essay"}, {"difficulty": 9}, {"origin": "x"}, {"page": 0}, {"page_size": 0}):
        assert client.get(BASE, params=bad).status_code == 422

    first_page = client.get(BASE, params={"page": 1, "page_size": 2}).json()["data"]
    assert first_page["total"] == 3 and first_page["pages"] == 2 and len(first_page["items"]) == 2
    second_page = client.get(BASE, params={"page": 2, "page_size": 2}).json()["data"]
    assert len(second_page["items"]) == 1
    assert {item["id"] for item in first_page["items"] + second_page["items"]} == {
        data["id"], short.json()["data"]["id"], judge_id,
    }

    patched = client.patch(f"{BASE}/{data['id']}", json={
        "difficulty": 5, "tags": ["新标签", "新标签"], "stem": "更新后的题干",
    })
    assert patched.status_code == 200, patched.text
    updated = patched.json()["data"]
    assert updated["difficulty"] == 5 and updated["tags"] == ["新标签"]
    assert updated["stem"] == "更新后的题干" and updated["origin"] == "manual"
    assert updated["answer"] == "B"

    bad_patch = client.patch(f"{BASE}/{data['id']}", json={"answer": "Z"})
    assert bad_patch.status_code == 422, bad_patch.text
    assert "答案" in bad_patch.json()["message"]
    assert client.patch(f"{BASE}/{data['id']}", json={"kb_id": "missing-kb"}).status_code == 404

    assert client.delete(f"{BASE}/{data['id']}").status_code == 200
    missing = client.get(f"{BASE}/{data['id']}")
    assert missing.status_code == 404 and missing.json() == MISSING
    assert client.patch(f"{BASE}/{data['id']}", json={"difficulty": 3}).status_code == 404
    assert client.delete(f"{BASE}/{data['id']}").status_code == 404
    assert client.get(BASE, params={"kb_id": kb["id"]}).json()["data"]["total"] == 1


def test_batch_difficulty_and_delete_reports_skips(client):
    kb = create_library(client, "批量库")
    ids = []
    for index in range(3):
        response = client.post(BASE, json=single_body(kb["id"], stem=f"批量题 {index}"))
        assert response.status_code == 200, response.text
        ids.append(response.json()["data"]["id"])

    changed = client.post(f"{BASE}/batch", json={
        "action": "difficulty", "ids": [ids[0], ids[1], "missing"], "difficulty": 4,
    })
    assert changed.status_code == 200, changed.text
    payload = changed.json()["data"]
    assert payload["updated"] == 2
    assert [item["id"] for item in payload["skipped"]] == ["missing"]
    assert client.get(f"{BASE}/{ids[0]}").json()["data"]["difficulty"] == 4
    assert client.get(f"{BASE}/{ids[2]}").json()["data"]["difficulty"] == 2

    deleted = client.post(f"{BASE}/batch", json={"action": "delete", "ids": [ids[0], ids[1]]})
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["updated"] == 2
    assert client.get(BASE, params={"kb_id": kb["id"]}).json()["data"]["total"] == 1

    for bad in (
        {"action": "x", "ids": ids},
        {"action": "delete", "ids": []},
        {"action": "delete", "ids": "x"},
        {"action": "difficulty", "ids": ids, "difficulty": 0},
    ):
        assert client.post(f"{BASE}/batch", json=bad).status_code == 422


def test_import_validates_rows_dedupes_by_owner_scope_and_roundtrips_json(client):
    kb = create_library(client, "导入库")
    kb2 = create_library(client, "导入库二")
    first_stem = "Imported Question 1：检索增强生成第一步？"
    payload = {"questions": [
        single_body(kb["id"], stem=first_stem, tags=["检索", "RAG"]),
        {
            "kb_id": kb["id"], "type": "judge", "stem": "导入题二：没有依据应说明没找到。",
            "options": [{"key": "A", "text": "正确"}, {"key": "B", "text": "错误"}],
            "answer": "正确", "difficulty": 3, "tags": ["依据"],
        },
        single_body(kb["id"], stem="  imported  question  1：检索增强生成第一步？  ", answer="b", tags=[]),
        single_body(kb["id"], stem="必错题", answer="Z"),
        single_body("missing-kb", stem="无效库题"),
        single_body(kb["id"], stem="来源无效题", source_refs=[
            {"document_id": "d1", "kb_id": kb2["id"]},
        ]),
        "not-a-dict",
    ]}
    imported = client.post(f"{BASE}/import", json=payload)
    assert imported.status_code == 200, imported.text
    data = imported.json()["data"]
    assert data["total"] == 7
    assert data["imported"] == 2
    assert data["duplicates"] == 1
    assert data["failed"] == 4
    results = data["results"]
    assert [item["row"] for item in results] == [1, 2, 3, 4, 5, 6, 7]
    assert results[0]["status"] == "created" and results[0]["key"] and results[0]["id"]
    assert results[1]["status"] == "created"
    assert results[2]["status"] == "duplicate" and results[2]["key"] == results[0]["key"]
    assert results[3]["status"] == "error" and results[3]["errors"][0]["field"] == "answer"
    assert results[4]["status"] == "error"
    assert results[4]["errors"][0]["field"] in ("kb_id", "kb_ids")
    assert "知识库" in results[4]["errors"][0]["message"]
    assert results[5]["status"] == "error" and results[5]["errors"][0]["field"] == "source_refs"
    assert results[6]["status"] == "error" and results[6]["errors"][0]["field"] == "row"

    listed = client.get(BASE, params={"kb_id": kb["id"], "page_size": 100}).json()["data"]
    assert listed["total"] == 2
    by_stem = {item["stem"]: item for item in listed["items"]}
    assert by_stem[first_stem]["tags"] == ["检索", "RAG"]
    assert by_stem[first_stem]["origin"] == "imported"
    detail = client.get(f"{BASE}/{results[0]['id']}").json()["data"]
    assert detail["tags"] == ["检索", "RAG"] and detail["answer"] == "B"

    again = client.post(f"{BASE}/import", json=payload).json()["data"]
    assert again["imported"] == 0 and again["duplicates"] == 3
    assert client.post(f"{BASE}/import", json={"items": []}).status_code == 422
    assert client.post(f"{BASE}/import", json={"questions": "x"}).status_code == 422

    exported = client.get(f"{BASE}/export", params={"kb_id": kb["id"], "type": "single"})
    assert exported.status_code == 200, exported.text
    assert "attachment" in exported.headers["content-disposition"]
    exported_data = exported.json()
    assert exported_data["version"] == 1 and len(exported_data["questions"]) == 1
    row = exported_data["questions"][0]
    assert row["stem"] == first_stem and row["answer"] == "B"
    assert row["tags"] == ["检索", "RAG"] and row["kb_ids"] == [kb["id"]]

    assert client.delete(f"{BASE}/{results[0]['id']}").status_code == 200
    restored = client.post(f"{BASE}/import", json=exported_data).json()["data"]
    assert restored["imported"] == 1 and restored["failed"] == 0
    detail2 = client.get(f"{BASE}/{restored['created_ids'][0]}").json()["data"]
    assert detail2["stem"] == first_stem and detail2["tags"] == ["检索", "RAG"]
    assert detail2["answer"] == "B"
    assert client.get(f"{BASE}/export", params={"kb_id": "missing-kb"}).status_code == 404


def test_sample_and_seed_demo_questions_are_available_in_bank(client):
    imported = client.post("/api/v1/sample/import")
    assert imported.status_code == 200, imported.text
    listed = client.get(BASE, params={"kb_id": "sample-study-buddy"}).json()["data"]
    assert listed["total"] == 5
    assert {item["id"] for item in listed["items"]} == {
        f"sample-q0{number}" for number in range(1, 6)
    }
    detail = client.get(f"{BASE}/sample-q01").json()["data"]
    assert detail["origin"] == "imported" and detail["answer"] == "B"
    assert detail["source_refs"][0]["document_id"] == "sample-doc-rag"

    from app.services.auth import Actor

    async def extend():
        rows = await client.app.state.db.conn.execute_fetchall(
            "SELECT id, username, role FROM app_user WHERE role='admin' LIMIT 1"
        )
        await client.app.state.onboarding.import_sample(Actor(*rows[0]), extended=True)

    client.portal.call(extend)
    listed = client.get(
        BASE, params={"kb_id": "sample-study-buddy", "page_size": 100}
    ).json()["data"]
    assert listed["total"] == 20
    assert {item["id"] for item in listed["items"]} == {
        f"sample-q{number:02d}" for number in range(1, 21)
    }
    types = {item["type"] for item in listed["items"]}
    assert {"single", "multiple", "judge", "blank", "short"} <= types
    assert client.get(
        BASE, params={"kb_id": "sample-study-buddy", "type": "short"}
    ).json()["data"]["total"] >= 1
    assert client.get(
        BASE, params={"kb_id": "sample-study-buddy", "q": "提示词"}
    ).json()["data"]["total"] >= 1
    short_detail = client.get(f"{BASE}/sample-q08").json()["data"]
    assert short_detail["rubric"]


def test_deleted_question_keeps_historical_attempt_readable_via_snapshot(client):
    kb = create_library(client, "历史库")
    q.upload_many(client, kb["id"], paragraphs=24)
    q.configure(client, {})
    generated = client.post("/api/v1/exams", json={
        "kb_id": kb["id"], "counts": {"single": 1}, "difficulty": 2,
    })
    assert generated.status_code == 200, generated.text
    exam = generated.json()["data"]
    question_id = exam["questions"][0]["id"]
    started = client.post(f"/api/v1/exams/{exam['id']}/attempts", json={})
    assert started.status_code == 200, started.text
    attempt_id = started.json()["data"]["id"]
    submitted = client.post(
        f"/api/v1/attempts/{attempt_id}/submit", json={"answers": {question_id: "Z"}}
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["data"]["wrong_count"] == 1

    detail = client.get(f"{BASE}/{question_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["origin"] == "generated"
    assert client.delete(f"{BASE}/{question_id}").status_code == 200
    assert client.get(f"{BASE}/{question_id}").status_code == 404

    history = client.get(f"/api/v1/attempts/{attempt_id}")
    assert history.status_code == 200, history.text
    item = history.json()["data"]["questions"][0]
    assert item["question_id"] == question_id and item["stem"]
    assert item["correct_answer"] == "B" and item["explanation"]


def test_member_isolation_and_revoked_source_hides_question(monkeypatch, local_data, static):
    with h.public_client(monkeypatch, static) as opened:
        h.login(opened)
        shared = h.make_library(opened, "共享题库")
        second_kb = h.make_library(opened, "第二共享")
        hidden = h.make_library(opened, "未授权库")
        token, _ = h.issue_invite(opened, shared["id"], second_kb["id"])
        opened.cookies.clear()
        redeemed = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token, "username": "甲", "password": "member-pass",
        })
        assert redeemed.status_code == 200, redeemed.text
        member = redeemed.json()["data"]["user"]
        headers = h.guard(opened)
        created = opened.post(BASE, json=single_body(shared["id"], stem="成员私题"), headers=headers)
        assert created.status_code == 200, created.text
        question_id = created.json()["data"]["id"]
        assert created.json()["data"]["owner_id"] == member["id"]
        forbidden = opened.post(BASE, json=single_body(hidden["id"], stem="越权题"), headers=headers)
        assert forbidden.status_code == 404, forbidden.text
        assert forbidden.json() == MISSING

        h.login(opened)
        assert opened.get(BASE).json()["data"]["total"] == 0
        assert opened.get(f"{BASE}/{question_id}").status_code == 404
        admin_q = opened.post(
            BASE, json=single_body(shared["id"], stem="管理员题"), headers=h.guard(opened)
        )
        assert admin_q.status_code == 200, admin_q.text
        token2, _ = h.issue_invite(opened, shared["id"])
        opened.cookies.clear()
        redeemed2 = opened.post("/api/v1/auth/invites/redeem", json={
            "token": token2, "username": "乙", "password": "member-pass",
        })
        assert redeemed2.status_code == 200, redeemed2.text
        other_headers = h.guard(opened)
        assert opened.get(f"{BASE}/{question_id}").status_code == 404
        assert opened.patch(
            f"{BASE}/{question_id}", json={"difficulty": 4}, headers=other_headers
        ).status_code == 404
        assert opened.delete(f"{BASE}/{question_id}", headers=other_headers).status_code == 404
        assert opened.get(BASE).json()["data"]["total"] == 0
        own_import = opened.post(f"{BASE}/import", json={
            "questions": [single_body(shared["id"], stem="成员私题", tags=["x"])],
        }, headers=other_headers)
        assert own_import.status_code == 200, own_import.text
        assert own_import.json()["data"]["imported"] == 1

        member_headers = login(opened, "甲", "member-pass")
        multi = opened.post(BASE, json={
            **single_body(shared["id"], stem="多库题"),
            "kb_ids": [shared["id"], second_kb["id"]],
        }, headers=member_headers)
        assert multi.status_code == 200, multi.text
        multi_id = multi.json()["data"]["id"]
        assert multi.json()["data"]["kb_ids"] == [shared["id"], second_kb["id"]]
        assert opened.get(BASE, params={"page_size": 100}).json()["data"]["total"] == 2

        admin_headers = login(opened)
        users = opened.get("/api/v1/members").json()["data"]
        member_row = next(item for item in users if item["username"] == "甲")
        revoked = opened.put(
            f"/api/v1/members/{member_row['id']}/libraries",
            json={"library_ids": [shared["id"]]},
            headers=admin_headers,
        )
        assert revoked.status_code == 200, revoked.text
        member_headers = login(opened, "甲", "member-pass")
        listed = opened.get(BASE, params={"page_size": 100}).json()["data"]
        assert listed["total"] == 1 and listed["items"][0]["id"] == question_id
        assert opened.get(f"{BASE}/{multi_id}").status_code == 404
        exported = opened.get(f"{BASE}/export").json()
        assert [row["stem"] for row in exported["questions"]] == ["成员私题"]

        admin_headers = login(opened)
        restored = opened.put(
            f"/api/v1/members/{member_row['id']}/libraries",
            json={"library_ids": [shared["id"], second_kb["id"]]},
            headers=admin_headers,
        )
        assert restored.status_code == 200, restored.text
        member_headers = login(opened, "甲", "member-pass")
        assert opened.get(f"{BASE}/{multi_id}").status_code == 200
        assert opened.get(BASE, params={"page_size": 100}).json()["data"]["total"] == 2
