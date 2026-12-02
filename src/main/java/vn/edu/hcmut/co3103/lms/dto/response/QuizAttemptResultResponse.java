package vn.edu.hcmut.co3103.lms.dto.response;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;

import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

public record QuizAttemptResultResponse(
        @JsonProperty("attempt_id") UUID attemptId,
        String status,
        @JsonProperty("auto_submitted") Boolean autoSubmitted,
        BigDecimal score,
        @JsonProperty("required_score") BigDecimal requiredScore,
        Boolean passed,
        @JsonProperty("submitted_at") OffsetDateTime submittedAt,
        @JsonProperty("final_score") BigDecimal finalScore,
        @JsonProperty("grading_method") String gradingMethod,
        @JsonProperty("attempt_number") Integer attemptNumber,
        @JsonProperty("started_at") OffsetDateTime startedAt,
        @JsonInclude(JsonInclude.Include.NON_NULL)
        List<QuestionResult> questions
) {
    public QuizAttemptResultResponse(
            UUID attemptId,
            String status,
            Boolean autoSubmitted,
            BigDecimal score,
            BigDecimal requiredScore,
            Boolean passed,
            OffsetDateTime submittedAt
    ) {
        this(attemptId, status, autoSubmitted, score, requiredScore, passed, submittedAt,
                null, null, null, null, null);
    }

    /**
     * Per-question submitted outcome without leaking unselected answer keys.
     * Populated only after an attempt is SUBMITTED and graded.
     */
    public record QuestionResult(
            @JsonProperty("question_id") UUID questionId,
            @JsonProperty("order_index") Integer orderIndex,
            @JsonProperty("question_type") String questionType,
            String content,
            @JsonProperty("points_awarded") BigDecimal pointsAwarded,
            @JsonProperty("points_deducted") BigDecimal pointsDeducted,
            @JsonProperty("points_earned") BigDecimal pointsEarned,
            @JsonProperty("is_correct") boolean correct,
            @JsonProperty("selected_option_ids") List<UUID> selectedOptionIds,
            List<OptionSummary> options
    ) {}

    public record OptionSummary(
            @JsonProperty("option_id") UUID optionId,
            String content,
            @JsonProperty("order_index") Integer orderIndex
    ) {}
}