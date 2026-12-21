package com.deepresearch.business.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

class ReportVersionDiffTest {
    private final ObjectMapper mapper = new ObjectMapper();

    private Map<String, Object> compare(Object before, Object after) {
        return ReportVersionDiff.compare("v2", "v1",
            Map.of("report_markdown", "before", "artifacts", before),
            Map.of("report_markdown", "after", "artifacts", after), mapper::writeValueAsString);
    }

    @Test
    void editsPrecedeAdditionsAndRemovalsWithExplicitMissingSides() {
        var old = Map.of("id", "same", "text", "old", "source_ids", List.of("A"));
        var updated = Map.of("id", "same", "text", "new", "source_ids", List.of("B"));
        var added = Map.of("id", "new", "text", "insert");
        var removed = Map.of("id", "gone", "text", "delete");
        var result = compare(Map.of("claims", List.of(removed, old)), Map.of("claims", List.of(added, updated)));
        assertThat(result).containsEntry("legacy", false).containsEntry("report_id", "v2").containsEntry("against", "v1")
            .containsEntry("before_report", "before").containsEntry("after_report", "after");
        var changes = (List<?>) result.get("changes");
        assertThat(changes).hasSize(3);
        assertThat(changes.get(0)).isEqualTo(Map.of("kind", "changed", "old", old, "new", updated));
        var insertion = (Map<?, ?>) changes.get(1);
        assertThat(insertion.get("kind")).isEqualTo("added");
        assertThat(insertion.containsKey("old")).isTrue();
        assertThat(insertion.get("old")).isNull();
        assertThat(insertion.get("new")).isEqualTo(added);
        var deletion = (Map<?, ?>) changes.get(2);
        assertThat(deletion.get("kind")).isEqualTo("removed");
        assertThat(deletion.get("old")).isEqualTo(removed);
        assertThat(deletion.containsKey("new")).isTrue();
        assertThat(deletion.get("new")).isNull();
    }

    @Test
    void oldArtifactsCompareCitationSetsAndNormalizeTypeAndLineEndings() {
        var before = Map.of("claims", List.of(Map.of("id", "1", "text", " a\r\nb ", "kind", "fact",
            "source_ids", List.of("A", "B", "A"))));
        var same = Map.of("id", "1", "text", "a\nb", "type", "fact", "source_ids", List.of("B", "A"));
        assertThat((List<?>) compare(before, Map.of("claims", List.of(same))).get("changes")).isEmpty();
        var changed = Map.of("id", "1", "text", "a\nb", "type", "fact", "evidence", List.of(), "source_ids", List.of("A"));
        var result = compare(before, Map.of("claims", List.of(changed)));
        var changes = (List<?>) result.get("changes");
        assertThat(changes).hasSize(1);
        assertThat(((Map<?, ?>) changes.getFirst()).get("kind")).isEqualTo("evidence_changed");
    }

    @Test
    void evidenceSnapshotsOverrideTransientCitationIdsAndRetrievalOrder() {
        var a = Map.of("url", "https://example.org/a", "text", "a");
        var b = Map.of("url", "https://example.org/b", "text", "b");
        var before = Map.of("claims", List.of(Map.of("id", "1", "text", "fact", "source_ids", List.of("W-1"),
            "evidence", List.of(a, b))));
        var after = Map.of("claims", List.of(Map.of("id", "1", "text", "fact", "source_ids", List.of("W-9"),
            "evidence", List.of(b, a, b))));
        assertThat((List<?>) compare(before, after).get("changes")).isEmpty();
    }

    @Test
    void eitherSideWithoutIdentifiedClaimsMarksTheComparisonAsLegacy() {
        var claims = Map.of("claims", List.of(Map.of("id", "A", "text", "claim")));
        assertThat(compare(Map.of(), claims)).containsEntry("legacy", true);
        assertThat(compare(claims, Map.of("claims", List.of(Map.of("text", "no id"))))).containsEntry("legacy", true);
    }
}
