package vn.edu.hcmut.co3103.lms.service.assessment;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.dto.request.SaveAnswerRequest;
import vn.edu.hcmut.co3103.lms.dto.response.QuizAttemptListResponse;
import vn.edu.hcmut.co3103.lms.dto.response.QuizAttemptResultResponse;
import vn.edu.hcmut.co3103.lms.dto.response.QuizAttemptStartResponse;
import vn.edu.hcmut.co3103.lms.dto.response.QuizAttemptStateResponse;
import vn.edu.hcmut.co3103.lms.dto.response.StudentQuizOverviewResponse;
import vn.edu.hcmut.co3103.lms.entity.Activity;
import vn.edu.hcmut.co3103.lms.entity.AttemptAnswer;
import vn.edu.hcmut.co3103.lms.entity.AttemptAnswerOption;
import vn.edu.hcmut.co3103.lms.entity.AttemptAnswerOptionId;
import vn.edu.hcmut.co3103.lms.entity.Class;
import vn.edu.hcmut.co3103.lms.entity.ClassMember;
import vn.edu.hcmut.co3103.lms.entity.Question;
import vn.edu.hcmut.co3103.lms.entity.QuestionOption;
import vn.edu.hcmut.co3103.lms.entity.Quiz;
import vn.edu.hcmut.co3103.lms.entity.QuizAttempt;
import vn.edu.hcmut.co3103.lms.repository.LmsUserAccessRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.AttemptAnswerOptionRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.AttemptAnswerRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.QuestionOptionRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.QuestionRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.QuizAttemptRepository;
import vn.edu.hcmut.co3103.lms.repository.assessment.QuizRepository;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

@Service
public class QuizAttemptService {
    private final AssessmentLocks locks;
    private final QuizRepository quizRepository;
    private final QuizAttemptRepository attemptRepository;
    private final QuestionRepository questionRepository;
    private final QuestionOptionRepository optionRepository;
    private final QuizConfigurationAccessService accessService;
    private final QuizGradingService gradingService;
    private final QuizAttemptSubmissionService submissionService;
    private final AttemptAnswerRepository answerRepository;
    private final AttemptAnswerOptionRepository selectedOptionRepository;
    private final LmsUserAccessRepository userAccessRepository;

    public QuizAttemptService(AssessmentLocks locks,
                              QuizRepository quizRepository,
                              QuizAttemptRepository attemptRepository,
                              QuestionRepository questionRepository,
                              QuestionOptionRepository optionRepository,
                              QuizConfigurationAccessService accessService,
                              QuizGradingService gradingService,
                              QuizAttemptSubmissionService submissionService,
                              AttemptAnswerRepository answerRepository,
                              AttemptAnswerOptionRepository selectedOptionRepository) {
        this(locks, quizRepository, attemptRepository, questionRepository, optionRepository,
                accessService, gradingService, submissionService, answerRepository, selectedOptionRepository, null);
    }

    @Autowired
    public QuizAttemptService(AssessmentLocks locks,
                              QuizRepository quizRepository,
                              QuizAttemptRepository attemptRepository,
                              QuestionRepository questionRepository,
                              QuestionOptionRepository optionRepository,
                              QuizConfigurationAccessService accessService,
                              QuizGradingService gradingService,
                              QuizAttemptSubmissionService submissionService,
                              AttemptAnswerRepository answerRepository,
                              AttemptAnswerOptionRepository selectedOptionRepository,
                              LmsUserAccessRepository userAccessRepository) {
        this.locks = locks;
        this.quizRepository = quizRepository;
        this.attemptRepository = attemptRepository;
        this.questionRepository = questionRepository;
        this.optionRepository = optionRepository;
        this.accessService = accessService;
        this.gradingService = gradingService;
        this.submissionService = submissionService;
        this.answerRepository = answerRepository;
        this.selectedOptionRepository = selectedOptionRepository;
        this.userAccessRepository = userAccessRepository;
    }

    @Transactional(readOnly = true)
    public QuizAttemptListResponse listAttempts(UUID quizId, UUID tutorId, int page, int size) {
        if (page < 1 || size < 1 || size > 100) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "INVALID_QUERY_PARAMETER");
        }
        Quiz quiz = quizRepository.findById(quizId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "QUIZ_NOT_FOUND"));
        accessService.requireOwningTutor(quiz.getActivity(), tutorId);

        Page<QuizAttempt> result = attemptRepository.findByQuiz_Id(quizId,
                PageRequest.of(page - 1, size, Sort.by(Sort.Order.desc("startedAt"), Sort.Order.desc("id"))));
        List<QuizAttempt> pageAttempts = result.getContent();

        Map<UUID, LmsUserAccess> usersById = loadUsersById(pageAttempts.stream()
                .map(attempt -> attempt.getClassMember().getStudentId())
                .collect(Collectors.toSet()));

        Set<UUID> memberIds = pageAttempts.stream()
                .map(attempt -> attempt.getClassMember().getClassMemberId())
                .collect(Collectors.toSet());
        Map<UUID, BigDecimal> finalScoresByMember = computeFinalScoresByMember(quiz, memberIds);
        BigDecimal requiredScore = quiz.getRequiredScore();

        List<QuizAttemptListResponse.Item> items = pageAttempts.stream()
                .map(attempt -> {
                    UUID studentId = attempt.getClassMember().getStudentId();
                    LmsUserAccess user = usersById.get(studentId);
                    boolean attemptGraded = "SUBMITTED".equals(attempt.getStatus())
                            && attempt.getScore() != null && attempt.getGradedAt() != null;
                    BigDecimal finalScore = attemptGraded
                            ? finalScoresByMember.get(attempt.getClassMember().getClassMemberId())
                            : null;
                    Boolean passed = !attemptGraded || requiredScore == null || finalScore == null
                            ? null : finalScore.compareTo(requiredScore) >= 0;
                    return new QuizAttemptListResponse.Item(
                            attempt.getId(),
                            studentId,
                            user != null ? user.getFullName() : null,
                            user != null ? user.getEmail() : null,
                            attempt.getAttemptNumber(),
                            attempt.getStatus(),
                            attempt.getStartedAt(),
                            attempt.getSubmittedAt(),
                            attempt.getAutoSubmitted(),
                            attempt.getScore(),
                            finalScore,
                            requiredScore,
                            quiz.getGradingMethod(),
                            passed);
                })
                .toList();
        return new QuizAttemptListResponse(items, result.getNumber() + 1, result.getSize(),
                result.getTotalElements(), result.getTotalPages());
    }

    @Transactional(readOnly = true)
    public StudentQuizOverviewResponse getStudentOverview(UUID activityId, UUID studentId) {
        Quiz quiz = quizRepository.findByActivity_ActivityId(activityId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "QUIZ_NOT_FOUND"));
        Activity activity = quiz.getActivity();
        var context = accessService.requireStudentReadOnlyMember(activity, studentId);
        ClassMember member = context.member();
        Class targetClass = context.targetClass();

        List<QuizAttempt> allAttempts = attemptRepository
                .findByQuiz_IdAndClassMember_ClassMemberIdOrderByAttemptNumber(quiz.getId(), member.getClassMemberId());
        int attemptsUsed = allAttempts.size();
        int attemptsAllowed = quiz.getAttemptsAllowed();
        int attemptsRemaining = Math.max(0, attemptsAllowed - attemptsUsed);

        List<QuizAttempt> submittedAttempts = allAttempts.stream()
                .filter(attempt -> "SUBMITTED".equals(attempt.getStatus()))
                .toList();
        BigDecimal finalScore = QuizGradingService.calculateFinalGradeFromSubmitted(
                quiz.getGradingMethod(), submittedAttempts);
        BigDecimal requiredScore = quiz.getRequiredScore();
        Boolean passed = finalScore == null || requiredScore == null
                ? null : finalScore.compareTo(requiredScore) >= 0;

        boolean hasQuestions = hasPublishedQuestions(quiz);
        OffsetDateTime now = OffsetDateTime.now();

        QuizAttempt activeAttempt = allAttempts.stream()
                .filter(attempt -> "IN_PROGRESS".equals(attempt.getStatus()))
                .findFirst()
                .orElse(null);

        boolean archived = targetClass.getStatus() == Class.ClassStatus.ARCHIVED;
        String eligibilityState;
        boolean canStartOrResume;
        StudentQuizOverviewResponse.InProgressAttempt inProgressView = null;

        if (archived) {
            eligibilityState = "CLASS_ARCHIVED";
            canStartOrResume = false;
        } else {
            var action = QuizAttemptEligibility.evaluate(
                    new QuizAttemptEligibility.Window(
                            quiz.getTimeLimitMinutes(), attemptsAllowed, quiz.getOpeningTime(), quiz.getDeadline()),
                    allAttempts.stream().map(a -> new QuizAttemptEligibility.Attempt(a.getStatus(), a.getStartedAt())).toList(),
                    activeAttempt != null || hasQuestions,
                    now);
            switch (action) {
                case RESUME -> {
                    eligibilityState = "RESUME";
                    canStartOrResume = true;
                    if (activeAttempt != null) {
                        OffsetDateTime endAt = calculateEndAt(activeAttempt.getStartedAt(), quiz);
                        long remainingSeconds = Math.max(0, Duration.between(now, endAt).getSeconds());
                        inProgressView = new StudentQuizOverviewResponse.InProgressAttempt(
                                activeAttempt.getId(),
                                activeAttempt.getAttemptNumber(),
                                activeAttempt.getStartedAt(),
                                endAt,
                                remainingSeconds);
                    }
                }
                case START -> {
                    eligibilityState = "AVAILABLE";
                    canStartOrResume = true;
                }
                case EXPIRED_IN_PROGRESS -> {
                    eligibilityState = "EXPIRED_IN_PROGRESS";
                    canStartOrResume = false;
                }
                case ATTEMPT_LIMIT_REACHED -> {
                    eligibilityState = "ATTEMPTS_EXHAUSTED";
                    canStartOrResume = false;
                }
                case NOT_AVAILABLE -> {
                    canStartOrResume = false;
                    if (quiz.getOpeningTime() != null && now.isBefore(quiz.getOpeningTime())) {
                        eligibilityState = "NOT_OPEN";
                    } else if (quiz.getDeadline() != null && !now.isBefore(quiz.getDeadline())) {
                        eligibilityState = "DEADLINE_PASSED";
                    } else {
                        eligibilityState = "UNAVAILABLE";
                    }
                }
                default -> {
                    eligibilityState = "UNAVAILABLE";
                    canStartOrResume = false;
                }
            }
        }

        List<StudentQuizOverviewResponse.AttemptSummary> summaries = allAttempts.stream()
                .sorted(Comparator.comparing(QuizAttempt::getAttemptNumber, Comparator.nullsLast(Comparator.reverseOrder())))
                .map(attempt -> new StudentQuizOverviewResponse.AttemptSummary(
                        attempt.getId(),
                        attempt.getAttemptNumber(),
                        attempt.getStatus(),
                        attempt.getStartedAt(),
                        attempt.getSubmittedAt(),
                        attempt.getAutoSubmitted(),
                        attempt.getScore(),
                        attempt.getGradedAt()))
                .toList();

        return new StudentQuizOverviewResponse(
                quiz.getId(),
                activity.getActivityId(),
                targetClass.getClassId(),
                targetClass.getStatus().name(),
                activity.getTitle(),
                activity.getDescription(),
                quiz.getTimeLimitMinutes(),
                attemptsAllowed,
                attemptsUsed,
                attemptsRemaining,
                quiz.getGradingMethod(),
                quiz.getOpeningTime(),
                quiz.getDeadline(),
                requiredScore,
                finalScore,
                passed,
                hasQuestions,
                canStartOrResume,
                eligibilityState,
                inProgressView,
                summaries);
    }

    @Transactional
    public StartResult startOrResume(UUID quizId, UUID studentId) {
        locks.lockQuiz(quizId);
        Quiz quiz = quizRepository.findLockedById(quizId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "QUIZ_NOT_FOUND"));
        Activity activity = quiz.getActivity();
        ClassMember member = accessService.requireEligibleStudent(activity, studentId);
        OffsetDateTime now = OffsetDateTime.now();

        List<QuizAttempt> attempts = attemptRepository.findByQuiz_IdAndClassMember_ClassMemberIdOrderByAttemptNumber(
                quizId, member.getClassMemberId());
        var eligibility = QuizAttemptEligibility.evaluate(new QuizAttemptEligibility.Window(
                        quiz.getTimeLimitMinutes(), quiz.getAttemptsAllowed(), quiz.getOpeningTime(), quiz.getDeadline()),
                attempts.stream().map(a -> new QuizAttemptEligibility.Attempt(a.getStatus(), a.getStartedAt())).toList(),
                attempts.stream().anyMatch(a -> "IN_PROGRESS".equals(a.getStatus())) || hasPublishedQuestions(quiz), now);
        if (eligibility == QuizAttemptEligibility.Action.RESUME) {
            QuizAttempt attempt = attempts.stream().filter(a -> "IN_PROGRESS".equals(a.getStatus())).findFirst().orElseThrow();
            OffsetDateTime endAt = calculateEndAt(attempt.getStartedAt(), quiz);
            return new StartResult(HttpStatus.OK, toResponse(attempt, endAt, now));
        }
        if (eligibility == QuizAttemptEligibility.Action.NOT_AVAILABLE
                || eligibility == QuizAttemptEligibility.Action.EXPIRED_IN_PROGRESS) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "QUIZ_NOT_AVAILABLE");
        }
        long usedAttempts = attempts.size();
        if (eligibility == QuizAttemptEligibility.Action.ATTEMPT_LIMIT_REACHED) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "ATTEMPT_LIMIT_REACHED");
        }

        QuizAttempt attempt = new QuizAttempt();
        attempt.setQuiz(quiz);
        attempt.setClassMember(member);
        attempt.setAttemptNumber((int) usedAttempts + 1);
        attempt.setStatus("IN_PROGRESS");
        attempt.setStartedAt(now);
        attempt.setAutoSubmitted(false);
        attempt = attemptRepository.saveAndFlush(attempt);
        return new StartResult(HttpStatus.CREATED, toResponse(attempt, calculateEndAt(now, quiz), now));
    }

    private boolean hasPublishedQuestions(Quiz quiz) {
        return !questionRepository.findByQuiz_IdOrderByOrderIndex(quiz.getId()).isEmpty();
    }

    static OffsetDateTime calculateEndAt(OffsetDateTime startedAt, Quiz quiz) {
        return QuizAttemptEligibility.endAt(startedAt, quiz.getTimeLimitMinutes(), quiz.getDeadline());
    }

    static boolean hasReachedEndAt(OffsetDateTime endAt, OffsetDateTime now) {
        return !now.isBefore(endAt);
    }

    private QuizAttemptStartResponse toResponse(QuizAttempt attempt, OffsetDateTime endAt, OffsetDateTime now) {
        List<QuizAttemptStartResponse.Question> questions = questionRepository
                .findByQuiz_IdOrderByOrderIndex(attempt.getQuiz().getId()).stream()
                .map(this::toQuestionResponse).toList();
        long remainingSeconds = Math.max(0, Duration.between(now, endAt).getSeconds());
        return new QuizAttemptStartResponse(attempt.getId(), attempt.getQuiz().getId(),
                attempt.getAttemptNumber(), attempt.getStatus(), attempt.getStartedAt(), endAt,
                remainingSeconds, questions);
    }

    private QuizAttemptStartResponse.Question toQuestionResponse(Question question) {
        List<QuizAttemptStartResponse.Option> options = optionRepository
                .findByQuestion_IdOrderByOrderIndex(question.getId()).stream()
                .map(option -> new QuizAttemptStartResponse.Option(option.getId(), option.getContent(),
                        option.getOrderIndex())).toList();
        return new QuizAttemptStartResponse.Question(question.getId(), question.getQuestionType(),
                question.getContent(), question.getPointsAwarded(), question.getPointsDeducted(),
                question.getOrderIndex(), options);
    }

    @Transactional
    public void saveAnswer(UUID attemptId, UUID questionId, UUID studentId, SaveAnswerRequest request) {
        QuizAttempt attempt = requireEditableAttempt(attemptId, studentId);

        Question question = questionRepository.findByIdAndQuiz_Id(questionId, attempt.getQuiz().getId())
                .orElseThrow(() -> new ResponseStatusException(
                        HttpStatus.NOT_FOUND, "ATTEMPT_OR_QUESTION_NOT_FOUND"));
        if (request == null || request.selectedOptionIds() == null || request.selectedOptionIds().isEmpty()) {
            throw invalidAnswer();
        }
        List<UUID> selectedIds = request.selectedOptionIds();
        Set<UUID> distinctIds = new HashSet<>(selectedIds);
        if (distinctIds.size() != selectedIds.size()
                || (("MCQ_SINGLE".equals(question.getQuestionType())
                || "TRUE_FALSE".equals(question.getQuestionType())) && selectedIds.size() != 1)) {
            throw invalidAnswer();
        }
        List<QuestionOption> options = optionRepository.findAllById(distinctIds);
        if (options.size() != distinctIds.size()
                || options.stream().anyMatch(option -> !option.getQuestion().getId().equals(questionId))) {
            throw invalidAnswer();
        }

        AttemptAnswer answer = answerRepository.findByAttempt_IdAndQuestion_Id(attemptId, questionId)
                .orElseGet(AttemptAnswer::new);
        answer.setAttempt(attempt);
        answer.setQuestion(question);
        answer.setIsCorrect(false);
        answer.setPointsEarned(BigDecimal.ZERO);
        AttemptAnswer savedAnswer = answerRepository.saveAndFlush(answer);

        List<AttemptAnswerOption> previous = selectedOptionRepository.findByAnswer_Id(savedAnswer.getId());
        if (!previous.isEmpty()) selectedOptionRepository.deleteAll(previous);
        selectedOptionRepository.flush();

        List<AttemptAnswerOption> selectedLinks = options.stream().map(option -> {
            AttemptAnswerOptionId id = new AttemptAnswerOptionId();
            id.setAnswerId(savedAnswer.getId());
            id.setOptionId(option.getId());
            AttemptAnswerOption link = new AttemptAnswerOption();
            link.setId(id);
            link.setAnswer(savedAnswer);
            link.setOption(option);
            return link;
        }).toList();
        selectedOptionRepository.saveAll(selectedLinks);
    }

    @Transactional
    public void clearAnswer(UUID attemptId, UUID questionId, UUID studentId) {
        QuizAttempt attempt = requireEditableAttempt(attemptId, studentId);
        if (questionRepository.findByIdAndQuiz_Id(questionId, attempt.getQuiz().getId()).isEmpty()) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "ATTEMPT_OR_QUESTION_NOT_FOUND");
        }
        answerRepository.findByAttempt_IdAndQuestion_Id(attemptId, questionId)
                .ifPresent(answerRepository::delete);
    }

    public QuizAttemptResultResponse submit(UUID attemptId, UUID studentId) {
        submissionService.submit(attemptId, studentId);
        return submissionService.gradeIfPending(attemptId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "ATTEMPT_NOT_FOUND"));
    }

    @Transactional(readOnly = true)
    public QuizAttemptResultResponse getResult(UUID attemptId, UUID userId) {
        QuizAttempt attempt = findResultVisibleAttempt(attemptId, userId);
        if (!"SUBMITTED".equals(attempt.getStatus())) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "ATTEMPT_NOT_SUBMITTED");
        }
        return toResultResponse(attempt);
    }

    @Transactional(readOnly = true)
    public QuizAttemptStateResponse getAttemptState(UUID attemptId, UUID userId) {
        QuizAttempt attempt = findVisibleAttempt(attemptId, userId);

        OffsetDateTime now = OffsetDateTime.now();
        OffsetDateTime endAt = calculateEndAt(attempt.getStartedAt(), attempt.getQuiz());
        long remainingSeconds = "IN_PROGRESS".equals(attempt.getStatus())
                ? Math.max(0, Duration.between(now, endAt).getSeconds()) : 0;

        var answers = answerRepository.findByAttempt_Id(attemptId).stream()
                .collect(Collectors.toMap(
                        answer -> answer.getQuestion().getId(),
                        answer -> selectedOptionRepository.findByAnswer_Id(answer.getId()).stream()
                                .map(link -> link.getOption().getId()).toList()));
        List<QuizAttemptStateResponse.Question> questions = questionRepository
                .findByQuiz_IdOrderByOrderIndex(attempt.getQuiz().getId()).stream()
                .map(question -> {
                    List<QuizAttemptStateResponse.Option> options = optionRepository
                            .findByQuestion_IdOrderByOrderIndex(question.getId()).stream()
                            .map(option -> new QuizAttemptStateResponse.Option(option.getId(),
                                    option.getContent(), option.getOrderIndex())).toList();
                    return new QuizAttemptStateResponse.Question(question.getId(), question.getQuestionType(),
                            question.getContent(), question.getPointsAwarded(), question.getPointsDeducted(),
                            question.getOrderIndex(), options,
                            answers.getOrDefault(question.getId(), List.of()));
                }).toList();

        return new QuizAttemptStateResponse(attempt.getId(), attempt.getQuiz().getId(),
                attempt.getAttemptNumber(), attempt.getStatus(), attempt.getStartedAt(), endAt,
                remainingSeconds, questions);
    }

    private QuizAttempt findVisibleAttempt(UUID attemptId, UUID userId) {
        QuizAttempt attempt = attemptRepository.findById(attemptId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "ATTEMPT_NOT_FOUND"));
        if (attempt.getClassMember().getStudentId().equals(userId)) {
            accessService.requireEligibleStudent(attempt.getQuiz().getActivity(), userId);
        } else {
            accessService.requireOwningTutor(attempt.getQuiz().getActivity(), userId);
        }
        return attempt;
    }

    private QuizAttempt findResultVisibleAttempt(UUID attemptId, UUID userId) {
        QuizAttempt attempt = attemptRepository.findById(attemptId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "ATTEMPT_NOT_FOUND"));
        if (attempt.getClassMember().getStudentId().equals(userId)) {
            accessService.requireStudentHistoricalAttemptAccess(attempt.getQuiz().getActivity(), userId);
        } else {
            accessService.requireOwningTutor(attempt.getQuiz().getActivity(), userId);
        }
        return attempt;
    }

    private QuizAttemptResultResponse toResultResponse(QuizAttempt attempt) {
        BigDecimal requiredScore = attempt.getQuiz().getRequiredScore();
        boolean graded = "SUBMITTED".equals(attempt.getStatus())
                && attempt.getScore() != null && attempt.getGradedAt() != null;
        BigDecimal finalScore = graded ? gradingService.calculateFinalGrade(attempt) : null;
        Boolean passed = !graded || requiredScore == null || finalScore == null
                ? null : finalScore.compareTo(requiredScore) >= 0;
        List<QuizAttemptResultResponse.QuestionResult> questionResults = graded
                ? buildQuestionResults(attempt) : null;
        return new QuizAttemptResultResponse(
                attempt.getId(),
                attempt.getStatus(),
                attempt.getAutoSubmitted(),
                attempt.getScore(),
                requiredScore,
                passed,
                attempt.getSubmittedAt(),
                finalScore,
                attempt.getQuiz().getGradingMethod(),
                attempt.getAttemptNumber(),
                attempt.getStartedAt(),
                questionResults);
    }

    private List<QuizAttemptResultResponse.QuestionResult> buildQuestionResults(QuizAttempt attempt) {
        List<Question> questions = questionRepository.findByQuiz_IdOrderByOrderIndex(attempt.getQuiz().getId());
        if (questions == null || questions.isEmpty()) {
            return List.of();
        }
        List<UUID> questionIds = questions.stream().map(Question::getId).toList();
        Map<UUID, List<QuizAttemptResultResponse.OptionSummary>> optionsByQuestion = optionRepository
                .findByQuestion_IdInOrderByQuestion_IdAscOrderIndexAsc(questionIds).stream()
                .collect(Collectors.groupingBy(
                        option -> option.getQuestion().getId(),
                        Collectors.mapping(
                                option -> new QuizAttemptResultResponse.OptionSummary(
                                        option.getId(), option.getContent(), option.getOrderIndex()),
                                Collectors.toList())));
        List<AttemptAnswer> attemptAnswers = answerRepository.findByAttempt_Id(attempt.getId());
        Map<UUID, AttemptAnswer> answerByQuestion = attemptAnswers.stream()
                .collect(Collectors.toMap(a -> a.getQuestion().getId(), Function.identity(), (a, b) -> b));
        Map<UUID, List<UUID>> selectedByQuestion = new HashMap<>();
        for (AttemptAnswer answer : attemptAnswers) {
            List<UUID> selected = selectedOptionRepository.findByAnswer_Id(answer.getId()).stream()
                    .map(link -> link.getOption().getId())
                    .toList();
            selectedByQuestion.put(answer.getQuestion().getId(), selected);
        }
        return questions.stream()
                .map(question -> {
                    AttemptAnswer answer = answerByQuestion.get(question.getId());
                    boolean correct = answer != null && Boolean.TRUE.equals(answer.getIsCorrect());
                    BigDecimal pointsEarned = answer != null && answer.getPointsEarned() != null
                            ? answer.getPointsEarned() : BigDecimal.ZERO;
                    return new QuizAttemptResultResponse.QuestionResult(
                            question.getId(),
                            question.getOrderIndex(),
                            question.getQuestionType(),
                            question.getContent(),
                            question.getPointsAwarded(),
                            question.getPointsDeducted(),
                            pointsEarned,
                            correct,
                            selectedByQuestion.getOrDefault(question.getId(), List.of()),
                            optionsByQuestion.getOrDefault(question.getId(), List.of()));
                })
                .toList();
    }

    private Map<UUID, LmsUserAccess> loadUsersById(Set<UUID> studentIds) {
        if (userAccessRepository == null || studentIds.isEmpty()) {
            return Map.of();
        }
        return userAccessRepository.findAllById(studentIds).stream()
                .collect(Collectors.toMap(LmsUserAccess::getUserId, Function.identity()));
    }

    private Map<UUID, BigDecimal> computeFinalScoresByMember(Quiz quiz, Set<UUID> memberIds) {
        if (memberIds.isEmpty()) {
            return Map.of();
        }
        Map<UUID, List<QuizAttempt>> submittedByMember = attemptRepository
                .findByQuiz_IdAndClassMember_ClassMemberIdInAndStatusOrderByAttemptNumber(
                        quiz.getId(), memberIds, "SUBMITTED")
                .stream()
                .collect(Collectors.groupingBy(attempt -> attempt.getClassMember().getClassMemberId()));
        Map<UUID, BigDecimal> result = new HashMap<>();
        for (Map.Entry<UUID, List<QuizAttempt>> entry : submittedByMember.entrySet()) {
            BigDecimal finalScore = QuizGradingService.calculateFinalGradeFromSubmitted(
                    quiz.getGradingMethod(), entry.getValue());
            if (finalScore != null) {
                result.put(entry.getKey(), finalScore);
            }
        }
        return result;
    }

    private QuizAttempt lockOwnedStudentAttempt(UUID attemptId, UUID studentId) {
        QuizAttempt attempt = findLockedAttemptAndQuiz(attemptId)
                .orElseThrow(() -> new ResponseStatusException(
                        HttpStatus.NOT_FOUND, "ATTEMPT_OR_QUESTION_NOT_FOUND"));
        if (!attempt.getClassMember().getStudentId().equals(studentId)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "FORBIDDEN");
        }
        return attempt;
    }

    private Optional<QuizAttempt> findLockedAttemptAndQuiz(UUID attemptId) {
        Optional<UUID> quizId = attemptRepository.findQuizIdByAttemptId(attemptId);
        if (quizId.isEmpty()) return Optional.empty();
        locks.lockQuiz(quizId.get());
        if (quizRepository.findLockedById(quizId.get()).isEmpty()) {
            return Optional.empty();
        }
        return attemptRepository.findLockedById(attemptId);
    }

    private QuizAttempt requireEditableAttempt(UUID attemptId, UUID studentId) {
        QuizAttempt attempt = lockOwnedStudentAttempt(attemptId, studentId);
        if (!"IN_PROGRESS".equals(attempt.getStatus())) throw expiredAttempt();
        OffsetDateTime endAt = calculateEndAt(attempt.getStartedAt(), attempt.getQuiz());
        if (hasReachedEndAt(endAt, OffsetDateTime.now())) throw expiredAttempt();
        accessService.requireEligibleStudent(attempt.getQuiz().getActivity(), studentId);
        return attempt;
    }

    private ResponseStatusException invalidAnswer() {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, "INVALID_ANSWER");
    }

    private ResponseStatusException expiredAttempt() {
        return new ResponseStatusException(HttpStatus.CONFLICT, "ATTEMPT_ALREADY_SUBMITTED_OR_EXPIRED");
    }

    public record StartResult(HttpStatus status, QuizAttemptStartResponse body) {}

    public void expireIfDue(UUID attemptId) {
        if (submissionService.submitIfDueOrAlreadySubmitted(attemptId)) submissionService.gradeIfPending(attemptId);
    }

    public void gradePendingSubmission(UUID attemptId) {
        submissionService.gradeIfPending(attemptId);
    }
}
