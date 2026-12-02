package vn.edu.hcmut.co3103.lms.service.progress;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.dto.response.AssessmentHistoryItem;
import vn.edu.hcmut.co3103.lms.dto.response.PageResponse;
import vn.edu.hcmut.co3103.lms.entity.QuizAttempt;
import vn.edu.hcmut.co3103.lms.repository.assessment.QuizAttemptRepository;
import vn.edu.hcmut.co3103.lms.repository.progress.AssessmentHistoryRepository;
import vn.edu.hcmut.co3103.lms.service.assessment.QuizGradingService;

import java.math.BigDecimal;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.stream.Collectors;

@Service
public class AssessmentHistoryService {
    private final AssessmentHistoryRepository historyRepository;
    private final QuizAttemptRepository quizAttemptRepository;

    public AssessmentHistoryService(AssessmentHistoryRepository historyRepository,
                                    QuizAttemptRepository quizAttemptRepository) {
        this.historyRepository = historyRepository;
        this.quizAttemptRepository = quizAttemptRepository;
    }

    // Use one snapshot for the authorized count, page and final grades.
    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public PageResponse<AssessmentHistoryItem> getHistory(
            UUID studentId,
            UUID classId,
            String type,
            int page,
            int size
    ) {
        if (page < 1 || size < 1 || size > 100 || (long) (page - 1) * size > Integer.MAX_VALUE) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "INVALID_QUERY_PARAMETER");
        }
        if (type != null && !type.equals("QUIZ") && !type.equals("ASSIGNMENT")) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "INVALID_QUERY_PARAMETER");
        }

        AssessmentHistoryRepository.HistoryPage historyPage =
                historyRepository.findStudentHistory(studentId, classId, type, page, size);
        List<AssessmentHistoryRepository.HistoryRow> rows = historyPage.rows();

        Map<UUID, BigDecimal> quizFinalScores = computeQuizFinalScores(studentId, rows);

        List<AssessmentHistoryItem> items = rows.stream()
                .map(row -> toItem(row, quizFinalScores))
                .toList();

        int totalPages = historyPage.totalItems() == 0
                ? 0
                : (int) ((historyPage.totalItems() + size - 1) / size);
        return new PageResponse<>(items, page, size, historyPage.totalItems(), totalPages);
    }

    private Map<UUID, BigDecimal> computeQuizFinalScores(
            UUID studentId,
            List<AssessmentHistoryRepository.HistoryRow> rows
    ) {
        Set<UUID> quizIds = rows.stream()
                .filter(row -> "QUIZ".equals(row.type()) && row.assessmentId() != null)
                .map(AssessmentHistoryRepository.HistoryRow::assessmentId)
                .collect(Collectors.toSet());
        if (quizIds.isEmpty()) {
            return Map.of();
        }
        Map<UUID, String> gradingMethodByQuiz = new HashMap<>();
        for (AssessmentHistoryRepository.HistoryRow row : rows) {
            if ("QUIZ".equals(row.type()) && row.assessmentId() != null && row.gradingMethod() != null) {
                gradingMethodByQuiz.putIfAbsent(row.assessmentId(), row.gradingMethod());
            }
        }
        Map<UUID, List<QuizAttempt>> submittedByQuiz = quizAttemptRepository
                .findByQuiz_IdInAndClassMember_StudentIdAndStatusOrderByAttemptNumber(quizIds, studentId, "SUBMITTED")
                .stream()
                .collect(Collectors.groupingBy(attempt -> attempt.getQuiz().getId()));
        Map<UUID, BigDecimal> result = new HashMap<>();
        for (Map.Entry<UUID, List<QuizAttempt>> entry : submittedByQuiz.entrySet()) {
            String method = gradingMethodByQuiz.get(entry.getKey());
            if (method == null && !entry.getValue().isEmpty()) {
                method = entry.getValue().getFirst().getQuiz().getGradingMethod();
            }
            if (method != null) {
                BigDecimal finalScore = QuizGradingService.calculateFinalGradeFromSubmitted(method, entry.getValue());
                if (finalScore != null) {
                    result.put(entry.getKey(), finalScore);
                }
            }
        }
        return result;
    }

    private static AssessmentHistoryItem toItem(
            AssessmentHistoryRepository.HistoryRow row,
            Map<UUID, BigDecimal> quizFinalScores
    ) {
        BigDecimal finalScore;
        Boolean passed;
        if ("QUIZ".equals(row.type())) {
            boolean graded = "SUBMITTED".equals(row.status()) && row.score() != null && row.gradedAt() != null;
            finalScore = graded ? quizFinalScores.get(row.assessmentId()) : null;
            passed = !graded || row.requiredScore() == null || finalScore == null
                    ? null : finalScore.compareTo(row.requiredScore()) >= 0;
        } else {
            finalScore = "GRADED".equals(row.status()) ? row.score() : null;
            passed = null;
        }
        return new AssessmentHistoryItem(
                row.attemptId(),
                row.submissionId(),
                row.classId(),
                row.classTitle(),
                row.classStatus(),
                row.lessonId(),
                row.activityId(),
                row.activityTitle(),
                row.assessmentId(),
                row.attemptNumber(),
                row.type(),
                row.status(),
                row.startedAt(),
                row.submittedAt(),
                row.gradedAt(),
                row.score(),
                finalScore,
                row.requiredScore(),
                row.gradingMethod(),
                passed,
                row.autoSubmitted(),
                row.late(),
                row.feedback(),
                row.fileName(),
                row.mimeType(),
                row.sizeBytes()
        );
    }
}
