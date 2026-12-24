from backend.research.evidence_policy import validate_claim
from backend.research.reporting import compact_limitations


def source(text, *, access="fulltext", domain="a.example", trust=""):
    return {"text": text, "access": access, "domain": domain, "trust_label": trust}


def test_strong_claims_need_literal_text_and_independent_sources():
    claim = "2025 年市场规模为 12%"
    assert not validate_claim(claim, [source("2025 年市场规模为 12%")])[0]
    assert validate_claim(claim, [source("2025 年市场规模为 12%", domain="a.example"),
                                  source("2025 年市场规模为 12%", domain="b.example")])[0]
    assert validate_claim(claim, [source("2025 年市场规模为 12%", trust="official")])[0]
    assert not validate_claim(claim, [source("2025 年市场规模为 10%", domain="a.example"),
                                      source("2025 年市场规模为 10%", domain="b.example")])[0]
    assert not validate_claim(claim, [source("2025 年市场规模为 12%", access="summary", domain="a.example"),
                                      source("2025 年市场规模为 12%", access="summary", domain="b.example")])[0]


def test_limitations_are_grouped_and_capped():
    limitations = compact_limitations(
        ["缺少市场规模原始统计", "缺少竞争对手披露", "缺少用户访谈"],
        ["两个来源的统计口径不一致", "更新时间不同"],
        ["一个网页正文无法访问", "一个搜索请求超时"],
        removed_claims=True,
        uses_summary=True,
    )
    assert len(limitations) == 4
    assert limitations[0].startswith("仍有 3 项研究缺口")
    assert limitations[1].startswith("存在 2 项信息口径冲突")


def test_limitations_preserve_specific_unresolved_information():
    gaps = ["资料未提供核查用时，不能据此计算效率。", "核查完成不能据此视为结论正确。"]
    limitations = compact_limitations(gaps + [gaps[0]], [], [], removed_claims=False, uses_summary=False)
    assert len(limitations) == 1
    assert limitations[0].startswith("仍有 2 项研究缺口")
    for gap in gaps:
        assert limitations[0].count(gap) == 1
