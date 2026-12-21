package com.deepresearch.business.service;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;

final class ReportVersionDiff {
    private ReportVersionDiff() {}

    static Map<String, Object> compare(String reportId, String against, Map<String, Object> before,
            Map<String, Object> after, Function<Object, String> json) {
        Map<String, Object> oldClaims = claimsById(before.get("artifacts"));
        Map<String, Object> newClaims = claimsById(after.get("artifacts"));
        List<Map<String, Object>> changes = new ArrayList<>();
        // The reader presents edits before additions and removals, in report order.
        newClaims.forEach((key, value) -> {
            if (!oldClaims.containsKey(key)) return;
            Object old = oldClaims.get(key);
            if (!logicalClaim(old).equals(logicalClaim(value)))
                changes.add(change("changed", old, value));
            else if (!evidenceIdentity(old, json).equals(evidenceIdentity(value, json)))
                changes.add(change("evidence_changed", old, value));
        });
        newClaims.forEach((key, value) -> {
            if (!oldClaims.containsKey(key)) changes.add(change("added", null, value));
        });
        oldClaims.forEach((key, value) -> {
            if (!newClaims.containsKey(key)) changes.add(change("removed", value, null));
        });
        return Map.of("report_id", reportId, "against", against, "before_report", before.get("report_markdown"),
            "after_report", after.get("report_markdown"), "changes", changes,
            "legacy", oldClaims.isEmpty() || newClaims.isEmpty());
    }

    private static Map<String, Object> change(String kind, Object before, Object after) {
        Map<String, Object> entry = new LinkedHashMap<>();
        entry.put("kind", kind);
        entry.put("old", before);
        entry.put("new", after);
        return entry;
    }

    private static Map<String, Object> logicalClaim(Object raw) {
        if (!(raw instanceof Map<?, ?> claim)) return Map.of();
        return Map.of("text", String.valueOf(claim.get("text")).strip().replace("\r\n", "\n"),
            "type", String.valueOf(claim.containsKey("type") ? claim.get("type") : claim.get("kind")));
    }

    private static List<String> evidenceIdentity(Object raw, Function<Object, String> json) {
        if (!(raw instanceof Map<?, ?> claim)) return List.of();
        List<String> identities = new ArrayList<>();
        if (claim.get("evidence") instanceof List<?> sources && !sources.isEmpty()) {
            for (Object source : sources) {
                if (!(source instanceof Map<?, ?> evidence)) continue;
                Map<String, Object> stable = new LinkedHashMap<>();
                for (String field : List.of("kind", "document_id", "index_version", "document_hash", "hash", "locator", "text", "url", "attachment_id")) {
                    Object value = evidence.get(field);
                    if (value != null && !(value instanceof String text && text.isBlank())) stable.put(field, value);
                }
                identities.add(json.apply(stable));
            }
        } else if (claim.get("source_ids") instanceof List<?> ids) {
            // Older artifacts lack source snapshots. A changed citation set must
            // remain visible rather than being silently treated as unchanged.
            ids.forEach(id -> identities.add(String.valueOf(id)));
        }
        return identities.stream().distinct().sorted().toList();
    }

    private static Map<String, Object> claimsById(Object artifacts) {
        Map<String, Object> result = new LinkedHashMap<>();
        if (artifacts instanceof Map<?, ?> map && map.get("claims") instanceof List<?> claims)
            for (Object claim : claims) if (claim instanceof Map<?, ?> entry && entry.get("id") != null)
                result.put(String.valueOf(entry.get("id")), claim);
        return result;
    }
}
