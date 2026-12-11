"""Representative opening recommendations use terminal and transition similarity."""
from weishu_app.application.lineup_clusters import clustered_recommendations, lineup_similarity


def card(name, terminal, middle, early, bonds):
    def stage(names):
        return {"units": [{"name": item} for item in names]}
    return {"title": name, "stages": [stage(early), stage(middle), stage(terminal)],
            "requiredBonds": bonds, "likes": 1, "comments": 0, "updated": "2026-12-10"}


def main():
    first = card("甲队", ["A", "B", "C"], ["A", "D"], ["E"], ["骑士"])
    same = card("甲队变体", ["A", "B", "C"], ["A", "D"], ["E"], ["骑士"])
    other_transition = card("另一路过渡", ["A", "B", "C"], ["X", "Y"], ["Z"], ["术师"])
    unrelated = card("完全不同", ["J", "K"], ["L"], ["M"], ["堡垒"])
    assert lineup_similarity(first, same) == 1
    assert lineup_similarity(first, unrelated) == 0
    assert lineup_similarity(first, other_transition) < .62
    results = clustered_recommendations([first, same, other_transition, unrelated])
    assert len(results) == 3
    assert any("相似阵容 2 套" in row["clusterLabel"] for row in results)
    assert sum("独立阵容" in row["clusterLabel"] for row in results) == 2
    assert len(clustered_recommendations([first, same, unrelated], limit=1)) == 1
    print("开局阵容聚类测试通过")


if __name__ == "__main__":
    main()
