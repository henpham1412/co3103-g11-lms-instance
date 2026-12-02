package vn.edu.hcmut.co3103.lms.dto.response;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import vn.edu.hcmut.co3103.lms.entity.ContentReport;

import java.time.Instant;
import java.util.UUID;

/**
 * The administrator view of a ContentReport (DOC-04 section 2.5.2). {@code target_available} is how
 * DOC-05 section 5.3 tells the Administrator that a retained report can no longer display its target.
 * Readable labels are resolved from current local projections while preserving original UUIDs.
 */
public record AdminContentReportResponse(
        @JsonProperty("report_id") UUID reportId,
        @JsonProperty("reporter_id") UUID reporterId,
        @JsonProperty("reporter_name") String reporterName,
        @JsonProperty("reporter_email") String reporterEmail,
        @JsonProperty("content_type") ContentReport.ContentType contentType,
        @JsonProperty("content_id") UUID contentId,
        @JsonProperty("target_title") String targetTitle,
        @JsonProperty("class_id") UUID classId,
        @JsonProperty("class_title") String classTitle,
        ContentReport.Reason reason,
        String description,
        ContentReport.ReportStatus status,
        @JsonProperty("reviewed_by") UUID reviewedBy,
        @JsonProperty("reviewed_by_name") String reviewedByName,
        @JsonProperty("reviewed_by_email") String reviewedByEmail,
        @JsonProperty("reviewed_at") Instant reviewedAt,
        @JsonProperty("created_at") Instant createdAt,
        @JsonProperty("target_available") boolean targetAvailable,
        @JsonInclude(JsonInclude.Include.NON_NULL)
        ModerationTargetResponse target
) {
    public static AdminContentReportResponse from(ContentReport report, boolean targetAvailable) {
        return from(report, targetAvailable, null);
    }

    public static AdminContentReportResponse from(ContentReport report, boolean targetAvailable, ModerationTargetResponse target) {
        return new AdminContentReportResponse(
                report.getReportId(),
                report.getReporterId(),
                null,
                null,
                report.getContentType(),
                report.getContentId(),
                target == null ? null : target.title(),
                target == null ? null : target.classId(),
                target == null ? null : target.classTitle(),
                report.getReason(),
                report.getDescription(),
                report.getStatus(),
                report.getReviewedBy(),
                null,
                null,
                report.getReviewedAt(),
                report.getCreatedAt(),
                targetAvailable,
                target
        );
    }
}
