package vn.edu.hcmut.co3103.lms.dto.response;

import com.fasterxml.jackson.annotation.JsonProperty;
import vn.edu.hcmut.co3103.lms.entity.QuizAttempt;

import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.UUID;

public record AssessmentHistoryItem(
        @JsonProperty("attempt_id") UUID attemptId,
        @JsonProperty("submission_id") UUID submissionId,
        @JsonProperty("class_id") UUID classId,
        @JsonProperty("class_title") String classTitle,
        @JsonProperty("class_status") String classStatus,
        @JsonProperty("lesson_id") UUID lessonId,
        @JsonProperty("activity_id") UUID activityId,
        @JsonProperty("activity_title") String activityTitle,
        @JsonProperty("assessment_id") UUID assessmentId,
        @JsonProperty("attempt_number") Integer attemptNumber,
        String type,
        String status,
        @JsonProperty("started_at") OffsetDateTime startedAt,
        @JsonProperty("submitted_at") OffsetDateTime submittedAt,
        @JsonProperty("graded_at") OffsetDateTime gradedAt,
        BigDecimal score,
        @JsonProperty("final_score") BigDecimal finalScore,
        @JsonProperty("required_score") BigDecimal requiredScore,
        @JsonProperty("grading_method") String gradingMethod,
        Boolean passed,
        @JsonProperty("auto_submitted") Boolean autoSubmitted,
        @JsonProperty("is_late") Boolean late,
        String feedback,
        @JsonProperty("file_name") String fileName,
        @JsonProperty("mime_type") String mimeType,
        @JsonProperty("size_bytes") Long sizeBytes
) {
    public AssessmentHistoryItem(
            UUID attemptId, UUID classId, UUID activityId, String activityTitle,
            Integer attemptNumber, String type, String status,
            OffsetDateTime startedAt, OffsetDateTime submittedAt, BigDecimal score, String feedback
    ) {
        this(attemptId, null, classId, null, null, null, activityId, activityTitle, null,
                attemptNumber, type, status, startedAt, submittedAt, null, score, null, null,
                null, null, null, null, feedback, null, null, null);
    }

    public static AssessmentHistoryItem from(QuizAttempt attempt) {
        return new AssessmentHistoryItem(
                attempt.getId(),
                null,
                attempt.getClassMember().getClassId(),
                null,
                null,
                attempt.getQuiz().getActivity().getLessonId(),
                attempt.getQuiz().getActivity().getActivityId(),
                attempt.getQuiz().getActivity().getTitle(),
                attempt.getQuiz().getId(),
                attempt.getAttemptNumber(),
                "QUIZ",
                attempt.getStatus(),
                attempt.getStartedAt(),
                attempt.getSubmittedAt(),
                attempt.getGradedAt(),
                attempt.getScore(),
                null,
                attempt.getQuiz().getRequiredScore(),
                attempt.getQuiz().getGradingMethod(),
                null,
                attempt.getAutoSubmitted(),
                null,
                null,
                null,
                null,
                null
        );
    }
}
