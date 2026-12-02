package vn.edu.hcmut.co3103.lms.dto.response;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

/**
 * Caller-scoped authoritative Student Quiz Overview (F09).
 * Returns configuration, activity metadata, exact attempt counts, canonical final grade,
 * and the caller's own attempt history without ever creating an attempt or exposing questions/answer keys.
 */
public record StudentQuizOverviewResponse(
        @JsonProperty("quiz_id") UUID quizId,
        @JsonProperty("activity_id") UUID activityId,
        @JsonProperty("class_id") UUID classId,
        @JsonProperty("class_status") String classStatus,
        String title,
        String description,
        @JsonProperty("time_limit_minutes") Integer timeLimitMinutes,
        @JsonProperty("attempts_allowed") Integer attemptsAllowed,
        @JsonProperty("attempts_used") int attemptsUsed,
        @JsonProperty("attempts_remaining") int attemptsRemaining,
        @JsonProperty("grading_method") String gradingMethod,
        @JsonProperty("opening_time") OffsetDateTime openingTime,
        @JsonProperty("deadline") OffsetDateTime deadline,
        @JsonProperty("required_score") BigDecimal requiredScore,
        @JsonProperty("final_score") BigDecimal finalScore,
        Boolean passed,
        @JsonProperty("has_questions") boolean hasQuestions,
        @JsonProperty("can_start_or_resume") boolean canStartOrResume,
        @JsonProperty("eligibility_state") String eligibilityState,
        @JsonProperty("in_progress_attempt") InProgressAttempt inProgressAttempt,
        List<AttemptSummary> attempts
) {
    public record InProgressAttempt(
            @JsonProperty("attempt_id") UUID attemptId,
            @JsonProperty("attempt_number") Integer attemptNumber,
            @JsonProperty("started_at") OffsetDateTime startedAt,
            @JsonProperty("end_at") OffsetDateTime endAt,
            @JsonProperty("remaining_seconds") long remainingSeconds
    ) {}

    public record AttemptSummary(
            @JsonProperty("attempt_id") UUID attemptId,
            @JsonProperty("attempt_number") Integer attemptNumber,
            String status,
            @JsonProperty("started_at") OffsetDateTime startedAt,
            @JsonProperty("submitted_at") OffsetDateTime submittedAt,
            @JsonProperty("auto_submitted") Boolean autoSubmitted,
            BigDecimal score,
            @JsonProperty("graded_at") OffsetDateTime gradedAt
    ) {}
}
