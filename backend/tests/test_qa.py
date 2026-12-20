

from app.rag.prompts.answer import COMMON_NOTICE, prefix
from app.rag.rerank import calibrated_score, fit_mapping, normalize_score


def test_templates_keep_original_question():
    assert prefix('kb', '原问题?') == '根据关键字原问题?, 检索到如下内容: '
    assert prefix('web', 'Q') == '在知识库中没有找到关于Q的相关内容, 以下是联网查询结果: '
    assert prefix('common', 'Q') == '在知识库中没有找到关于Q的相关内容, 以下是自我常识补充: '
    assert COMMON_NOTICE == '以上内容来自模型通用知识，请自行核实'


def test_unknown_and_missing_scores_fail_closed():
    for value in (None, float('nan'), float('inf'), '0.9', True):
        assert normalize_score(value, 'probability') is None
    assert normalize_score(2, 'probability') is None
    assert normalize_score(.99, 'unknown') is None
    assert normalize_score(0, 'logits') == .5
    assert normalize_score(.29, 'probability') == .29
    assert normalize_score(.30, 'probability') == .30


def test_calibration_requires_validated_matching_model():
    mapping = fit_mapping([(.1, 0), (.2, 0), (.8, 1), (.9, 1)])
    config = {'fingerprint': ['host', 'model', 3], 'validated': True, 'mapping': mapping}
    assert calibrated_score(.9, config, ['host', 'model', 3]) == 1
    assert calibrated_score(.9, config, ['host', 'other', 3]) is None
    config['validated'] = False
    assert calibrated_score(.9, config, ['host', 'model', 3]) is None


def test_configurable_fusion_and_bm25_ranking():
    from app.rag.qa import bm25_ranks, fuse_ranks

    ranks = [['a', 'b', 'c', 'd', 'x'], ['e', 'f', 'g', 'h', 'x']]
    assert fuse_ranks(ranks, 1)[0] == 'a'
    assert fuse_ranks(ranks, 60)[0] == 'x'
    docs = {'a': {'text': 'blue blue'}, 'b': {'text': 'blue red'}, 'c': {'text': 'green'}}
    assert bm25_ranks(['blue', 'red', 'missing'], docs) == [['a', 'b'], ['b'], []]


def test_duplicate_scores_are_pooled():
    assert fit_mapping([(.2,0),(.2,1),(.8,1)])[0] == [.2,.5]


def test_point_excerpt_is_one_line_and_stops_at_300_characters():
    from app.rag.qa import point_excerpt

    assert point_excerpt("  甲  \n 乙  ") == "甲 乙"
    assert point_excerpt("甲" * 301) == "甲" * 300
    assert point_excerpt(None) == ""


def test_graph_recall_keeps_fifteen_authorized_name_matches():
    from app.rag.qa import graph_rank

    nodes = ['蓝色']
    candidates = {
        f'c{index:02d}': {'text': '蓝色答案' if index < 18 else '其他'}
        for index in range(20)
    }
    ranked = graph_rank('蓝色是什么', nodes, candidates)
    assert ranked == [f'c{index:02d}' for index in range(15)]
    assert graph_rank('无关问题', nodes, candidates) == []
    assert 'secret' not in graph_rank('蓝色', nodes, {'ok': {'text': '蓝色'}})
