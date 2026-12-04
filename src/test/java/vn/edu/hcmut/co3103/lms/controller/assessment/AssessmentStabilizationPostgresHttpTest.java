package vn.edu.hcmut.co3103.lms.controller.assessment;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import vn.edu.hcmut.co3103.lms.security.jwt.JwtTestSupport;

import java.math.BigDecimal;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * End-to-end PostgreSQL HTTP regression tests for Workstream B:
 * F04 (Tutor attempts student_name), F05 (canonical final_score/passed),
 * F09 (caller-scoped student quiz overview), F10 (student submission download),
 * and F12 (combined Quiz + Assignment assessment history & post-grading quiz result detail).
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(AssessmentStabilizationPostgresHttpTest.Clocks.class)
class AssessmentStabilizationPostgresHttpTest {

    static final JwtTestSupport JWT = jwt();

    static JwtTestSupport jwt() {
        try {
            return new JwtTestSupport();
        } catch (Exception e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    @TestConfiguration(proxyBeanMethods = false)
    static class Clocks {
        @Bean
        @Primary
        Clock clock() {
            return JwtTestSupport.CLOCK;
        }
    }

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        registry.add("spring.security.oauth2.resourceserver.jwt.issuer-uri", () -> JwtTestSupport.ISSUER);
        registry.add("spring.security.oauth2.resourceserver.jwt.jwk-set-uri", JWT::jwksUri);
    }

    @AfterAll
    static void close() {
        JWT.close();
    }

    @Autowired
    JdbcTemplate db;

    @Autowired
    ObjectMapper mapper;

    @LocalServerPort
    int port;

    UUID tutorId, student1Id, student2Id;
    UUID classId, chapterId, lessonId, otherClassId;
    UUID quizActivityId, quizId, questionId, correctOptionId, wrongOptionId;
    UUID assignmentActivityId, assignmentId;

    @BeforeEach
    void setUp() {
        assertThat(db.queryForObject("SELECT version()", String.class)).contains("PostgreSQL 18");
        tutorId = seedUser("Tutor Alice", "alice-wb@example.test", "TUTOR");
        student1Id = seedUser("Student Ann", "ann-wb@example.test", "STUDENT");
        student2Id = seedUser("Student Ben", "ben-wb@example.test", "STUDENT");

        classId = seedClass();
        seedMember(classId, student1Id);
        seedMember(classId, student2Id);

        chapterId = UUID.randomUUID();
        db.update(
                "INSERT INTO chapter(chapter_id, class_id, title, sequence_order, status) VALUES (?, ?, 'Basics', 0, 'PUBLISHED')",
                chapterId, classId);

        lessonId = UUID.randomUUID();
        db.update(
                "INSERT INTO lesson(lesson_id, chapter_id, title, estimated_duration, sequence_order, status) "
                        + "VALUES (?, ?, 'Intro', 20, 0, 'PUBLISHED')",
                lessonId, chapterId);

        quizActivityId = UUID.randomUUID();
        db.update(
                "INSERT INTO activity(activity_id, lesson_id, title, description, activity_type, sequence_order, status) "
                        + "VALUES (?, ?, 'Quiz 1 - Fundamentals', 'Check core concepts', 'QUIZ', 0, 'PUBLISHED')",
                quizActivityId, lessonId);

        quizId = UUID.randomUUID();
        db.update(
                "INSERT INTO quiz(quiz_id, activity_id, time_limit_minutes, attempts_allowed, grading_method, deadline, required_score) "
                        + "VALUES (?, ?, 15, 2, 'HIGHEST', ?, 70.00)",
                quizId, quizActivityId, OffsetDateTime.now().plusDays(2));

        questionId = UUID.randomUUID();
        db.update(
                "INSERT INTO question(question_id, quiz_id, question_type, content, points_awarded, points_deducted, order_index) "
                        + "VALUES (?, ?, 'MCQ_SINGLE', '2 + 2 = ?', 1.00, 0.00, 0)",
                questionId, quizId);

        correctOptionId = UUID.randomUUID();
        wrongOptionId = UUID.randomUUID();
        db.update(
                "INSERT INTO question_option(option_id, question_id, content, is_correct, order_index) VALUES (?, ?, '4', true, 0)",
                correctOptionId, questionId);
        db.update(
                "INSERT INTO question_option(option_id, question_id, content, is_correct, order_index) VALUES (?, ?, '5', false, 1)",
                wrongOptionId, questionId);

        assignmentActivityId = UUID.randomUUID();
        db.update(
                "INSERT INTO activity(activity_id, lesson_id, title, description, activity_type, sequence_order, status) "
                        + "VALUES (?, ?, 'Assignment 1 - Essay', 'Upload your essay', 'ASSIGNMENT', 1, 'PUBLISHED')",
                assignmentActivityId, lessonId);

        assignmentId = UUID.randomUUID();
        db.update(
                "INSERT INTO assignment(assignment_id, activity_id, deadline, allow_late, allowed_file_types, max_file_size_mb) "
                        + "VALUES (?, ?, ?, true, 'txt', 5)",
                assignmentId, assignmentActivityId, OffsetDateTime.now().plusDays(2));
    }

    @AfterEach
    void tearDown() {
        db.update("DELETE FROM attempt_answer_option WHERE answer_id IN (SELECT answer_id FROM attempt_answer WHERE attempt_id IN (SELECT attempt_id FROM quiz_attempt WHERE quiz_id = ?))", quizId);
        db.update("DELETE FROM attempt_answer WHERE attempt_id IN (SELECT attempt_id FROM quiz_attempt WHERE quiz_id = ?)", quizId);
        db.update("DELETE FROM submission WHERE assignment_id = ?", assignmentId);
        db.update("DELETE FROM quiz_attempt WHERE quiz_id = ?", quizId);
        db.update("DELETE FROM question_option WHERE question_id = ?", questionId);
        db.update("DELETE FROM question WHERE quiz_id = ?", quizId);
        db.update("DELETE FROM quiz WHERE quiz_id = ?", quizId);
        db.update("DELETE FROM assignment WHERE assignment_id = ?", assignmentId);
        db.update("DELETE FROM activity WHERE lesson_id = ?", lessonId);
        db.update("DELETE FROM lesson WHERE chapter_id = ?", chapterId);
        db.update("DELETE FROM chapter WHERE class_id = ?", classId);
        db.update("DELETE FROM class_member WHERE class_id = ?", classId);
        db.update("DELETE FROM class WHERE class_id = ?", classId);
        if (otherClassId != null) {
            db.update("DELETE FROM class_member WHERE class_id = ?", otherClassId);
            db.update("DELETE FROM class WHERE class_id = ?", otherClassId);
        }
        for (UUID id : new UUID[]{tutorId, student1Id, student2Id}) {
            if (id != null) {
                db.update("DELETE FROM notification WHERE recipient_id = ?", id);
                db.update("DELETE FROM lms_user_access WHERE user_id = ?", id);
            }
        }
    }

    @Test
    void studentQuizOverviewTutorAttemptsAndCombinedAssessmentHistoryWorkEndToEnd() throws Exception {
        // 1. Before any attempt: Student 1 overview shows 0/2 used, null final_score, AVAILABLE, no questions leaked
        var initialOverview = send("GET", "/api/v1/activities/" + quizActivityId + "/quiz/overview", null, student1Id);
        assertThat(initialOverview.statusCode()).isEqualTo(200);
        JsonNode initJson = mapper.readTree(initialOverview.body());
        assertThat(initJson.get("title").asText()).isEqualTo("Quiz 1 - Fundamentals");
        assertThat(initJson.get("description").asText()).isEqualTo("Check core concepts");
        assertThat(initJson.get("attempts_used").asInt()).isZero();
        assertThat(initJson.get("attempts_allowed").asInt()).isEqualTo(2);
        assertThat(initJson.get("final_score").isNull()).isTrue();
        assertThat(initJson.get("passed").isNull()).isTrue();
        assertThat(initJson.get("eligibility_state").asText()).isEqualTo("AVAILABLE");
        assertThat(initJson.get("can_start_or_resume").asBoolean()).isTrue();
        assertThat(initJson.has("questions")).isFalse();
        assertThat(db.queryForObject("SELECT COUNT(*) FROM quiz_attempt WHERE quiz_id = ?", Integer.class, quizId)).isZero();

        // 2. Student 2 submits wrong answer -> real 0% score (not null!), passed=false
        UUID s2Attempt = startAnswerAndSubmit(student2Id, wrongOptionId);
        var s2Overview = send("GET", "/api/v1/activities/" + quizActivityId + "/quiz/overview", null, student2Id);
        assertThat(s2Overview.statusCode()).isEqualTo(200);
        JsonNode s2Json = mapper.readTree(s2Overview.body());
        assertThat(s2Json.get("attempts_used").asInt()).isEqualTo(1);
        assertThat(s2Json.get("final_score").decimalValue()).isEqualByComparingTo(BigDecimal.ZERO);
        assertThat(s2Json.get("passed").asBoolean()).isFalse();
        assertThat(s2Json.get("attempts").size()).isEqualTo(1);
        assertThat(s2Json.get("attempts").get(0).get("score").decimalValue()).isEqualByComparingTo(BigDecimal.ZERO);

        // 3. Student 1 attempt 1 = 0%, attempt 2 = 100% -> HIGHEST final_score = 100%, passed=true, ATTEMPTS_EXHAUSTED
        UUID s1Attempt1 = startAnswerAndSubmit(student1Id, wrongOptionId);
        UUID s1Attempt2 = startAnswerAndSubmit(student1Id, correctOptionId);

        var s1Overview = send("GET", "/api/v1/activities/" + quizActivityId + "/quiz/overview", null, student1Id);
        assertThat(s1Overview.statusCode()).isEqualTo(200);
        JsonNode s1Json = mapper.readTree(s1Overview.body());
        assertThat(s1Json.get("attempts_used").asInt()).isEqualTo(2);
        assertThat(s1Json.get("attempts_remaining").asInt()).isZero();
        assertThat(s1Json.get("final_score").decimalValue()).isEqualByComparingTo("100.00");
        assertThat(s1Json.get("passed").asBoolean()).isTrue();
        assertThat(s1Json.get("eligibility_state").asText()).isEqualTo("ATTEMPTS_EXHAUSTED");
        assertThat(s1Json.get("can_start_or_resume").asBoolean()).isFalse();
        assertThat(s1Json.get("attempts").size()).isEqualTo(2);

        // Student 2 cannot view Student 1's attempt result or list tutor attempts
        assertThat(send("GET", "/api/v1/quiz-attempts/" + s1Attempt2 + "/result", null, student2Id).statusCode()).isEqualTo(403);
        assertThat(send("GET", "/api/v1/quizzes/" + quizId + "/attempts", null, student1Id).statusCode()).isEqualTo(403);

        // 4. Student 1 result detail includes per-question correctness without exposing option is_correct answer keys
        var s1ResultRes = send("GET", "/api/v1/quiz-attempts/" + s1Attempt2 + "/result", null, student1Id);
        assertThat(s1ResultRes.statusCode()).isEqualTo(200);
        JsonNode s1Result = mapper.readTree(s1ResultRes.body());
        assertThat(s1Result.get("final_score").decimalValue()).isEqualByComparingTo("100.00");
        assertThat(s1Result.get("grading_method").asText()).isEqualTo("HIGHEST");
        assertThat(s1Result.get("passed").asBoolean()).isTrue();
        assertThat(s1Result.get("questions").size()).isEqualTo(1);
        JsonNode qResult = s1Result.get("questions").get(0);
        assertThat(qResult.get("is_correct").asBoolean()).isTrue();
        assertThat(qResult.get("points_earned").decimalValue()).isEqualByComparingTo("1.00");
        assertThat(qResult.get("selected_option_ids").get(0).asText()).isEqualTo(correctOptionId.toString());
        assertThat(qResult.get("options").get(0).has("is_correct")).isFalse();

        // 5. F04 + F05: Tutor attempts list includes student_name, student_email, final_score, and canonical passed
        var tutorAttemptsRes = send("GET", "/api/v1/quizzes/" + quizId + "/attempts?page=1&size=20", null, tutorId);
        assertThat(tutorAttemptsRes.statusCode()).isEqualTo(200);
        JsonNode items = mapper.readTree(tutorAttemptsRes.body()).get("items");
        assertThat(items.size()).isEqualTo(3);
        for (JsonNode item : items) {
            UUID sid = UUID.fromString(item.get("student_id").asText());
            if (sid.equals(student1Id)) {
                assertThat(item.get("student_name").asText()).isEqualTo("Student Ann");
                assertThat(item.get("student_email").asText()).isEqualTo("ann-wb@example.test");
                assertThat(item.get("final_score").decimalValue()).isEqualByComparingTo("100.00");
                assertThat(item.get("passed").asBoolean()).isTrue();
            } else {
                assertThat(item.get("student_name").asText()).isEqualTo("Student Ben");
                assertThat(item.get("final_score").decimalValue()).isEqualByComparingTo(BigDecimal.ZERO);
                assertThat(item.get("passed").asBoolean()).isFalse();
            }
        }

        // 6. F10: Student 1 submits assignment file, tutor grades it, Student 1 downloads own file, Student 2 gets 403
        UUID submissionId = uploadAssignment(student1Id, "solution.txt", "My solution content");
        var gradeRes = send("PATCH", "/api/v1/submissions/" + submissionId + "/grade",
                "{\"score\":92.5,\"feedback\":\"Great work!\"}", tutorId);
        assertThat(gradeRes.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(gradeRes.body()).get("student_name").asText()).isEqualTo("Student Ann");

        var ownerDownload = send("GET", "/api/v1/submissions/" + submissionId + "/file", null, student1Id);
        assertThat(ownerDownload.statusCode()).isEqualTo(200);
        assertThat(ownerDownload.body()).isEqualTo("My solution content");
        assertThat(ownerDownload.headers().firstValue("Content-Disposition").orElse("")).contains("solution.txt");
        assertThat(send("GET", "/api/v1/submissions/" + submissionId + "/file", null, student2Id).statusCode()).isEqualTo(403);

        // 7. F12: Combined Assessment History returns both Quiz attempts and Assignment submission with accurate pagination
        var allHistory = send("GET", "/api/v1/me/assessment-history?page=1&size=2", null, student1Id);
        assertThat(allHistory.statusCode()).isEqualTo(200);
        JsonNode allJson = mapper.readTree(allHistory.body());
        assertThat(allJson.get("total_items").asLong()).isEqualTo(3L);
        assertThat(allJson.get("total_pages").asInt()).isEqualTo(2);
        assertThat(allJson.get("items").size()).isEqualTo(2);
        assertThat(allJson.get("items").get(0).get("type").asText()).isEqualTo("ASSIGNMENT");
        assertThat(allJson.get("items").get(0).get("submission_id").asText()).isEqualTo(submissionId.toString());
        assertThat(allJson.get("items").get(0).get("class_title").asText()).isEqualTo("Workstream B Course");
        assertThat(allJson.get("items").get(0).get("feedback").asText()).isEqualTo("Great work!");
        assertThat(allJson.get("items").get(0).get("file_name").asText()).isEqualTo("solution.txt");

        var page2 = send("GET", "/api/v1/me/assessment-history?page=2&size=2", null, student1Id);
        assertThat(page2.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(page2.body()).get("items").size()).isEqualTo(1);
        assertThat(mapper.readTree(page2.body()).get("items").get(0).get("attempt_id").asText()).isEqualTo(s1Attempt1.toString());

        var assignmentOnly = send("GET", "/api/v1/me/assessment-history?type=ASSIGNMENT&class_id=" + classId, null, student1Id);
        assertThat(assignmentOnly.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(assignmentOnly.body()).get("total_items").asLong()).isEqualTo(1L);

        var quizOnly = send("GET", "/api/v1/me/assessment-history?type=QUIZ&class_id=" + classId, null, student1Id);
        assertThat(quizOnly.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(quizOnly.body()).get("total_items").asLong()).isEqualTo(2L);

        // A second enrolled class has no assessments and must filter out both row types.
        otherClassId = seedClass();
        seedMember(otherClassId, student1Id);
        assertThat(history(student1Id, "?class_id=" + otherClassId, 0, 0).size()).isZero();
        assertThat(history(student1Id, "?page=3&size=2", 3, 2).size()).isZero();

        UUID s2Submission = uploadAssignment(student2Id, "other.txt", "Another student's solution");
        JsonNode s2History = history(student2Id, "", 2, 1);
        assertThat(s2History.get(0).get("submission_id").asText()).isEqualTo(s2Submission.toString());
        assertThat(s2History.get(1).get("attempt_id").asText()).isEqualTo(s2Attempt.toString());
        history(student1Id, "", 3, 1);
        assertThat(send("GET", "/api/v1/quiz-attempts/" + s1Attempt2 + "/result", null, student2Id)
                .statusCode()).isEqualTo(403);

        // 8. Archive class -> Student 1 can still view read-only quiz overview (with persisted scores), while attempt result enforces LMS-8 409
        db.update("UPDATE class SET status = 'ARCHIVED' WHERE class_id = ?", classId);
        var archivedOverview = send("GET", "/api/v1/activities/" + quizActivityId + "/quiz/overview", null, student1Id);
        assertThat(archivedOverview.statusCode()).isEqualTo(200);
        JsonNode archivedOverviewJson = mapper.readTree(archivedOverview.body());
        assertThat(archivedOverviewJson.get("eligibility_state").asText()).isEqualTo("CLASS_ARCHIVED");
        assertThat(archivedOverviewJson.get("can_start_or_resume").asBoolean()).isFalse();
        assertThat(archivedOverviewJson.get("final_score").decimalValue()).isEqualByComparingTo("100.00");
        assertThat(send("GET", "/api/v1/quiz-attempts/" + s1Attempt2 + "/result", null, student1Id).statusCode()).isEqualTo(409);
        JsonNode archivedHistory = history(student1Id, "?class_id=" + classId, 3, 1);
        assertThat(archivedHistory.get(0).get("submission_id").asText()).isEqualTo(submissionId.toString());
        assertThat(archivedHistory.get(0).get("feedback").asText()).isEqualTo("Great work!");
        assertThat(archivedHistory.get(1).get("attempt_id").asText()).isEqualTo(s1Attempt2.toString());
        for (JsonNode item : archivedHistory) {
            assertThat(item.get("class_status").asText()).isEqualTo("ARCHIVED");
        }
        assertThat(send("GET", "/api/v1/submissions/" + submissionId + "/file", null, student1Id)
                .statusCode()).isEqualTo(200);

        // The archived read exception still requires current membership and published content.
        db.update("UPDATE chapter SET status = 'HIDDEN' WHERE chapter_id = ?", chapterId);
        assertThat(history(student1Id, "", 0, 0).size()).isZero();
        db.update("UPDATE chapter SET status = 'PUBLISHED' WHERE chapter_id = ?", chapterId);
        db.update("UPDATE class_member SET status = 'INACTIVE' WHERE class_id = ? AND student_id = ?", classId, student1Id);
        assertThat(history(student1Id, "", 0, 0).size()).isZero();
    }

    @Test
    void historyRequiresActiveMembershipAndRestoresOriginalRecordsAfterRejoining() throws Exception {
        seedHistory();
        JsonNode original = history(student1Id, "", 2, 1);
        String classPath = "/api/v1/classes/" + classId;
        UUID memberId = db.queryForObject(
                "SELECT class_member_id FROM class_member WHERE class_id = ? AND student_id = ?",
                UUID.class, classId, student1Id);

        assertThat(send("DELETE", classPath + "/membership", null, student1Id).statusCode()).isEqualTo(204);
        assertHistoryUnavailable("INACTIVE");

        db.update("UPDATE class SET enrollment_policy = 'APPROVAL_REQUIRED' WHERE class_id = ?", classId);
        assertThat(send("POST", classPath + "/join-requests", null, student1Id).statusCode()).isEqualTo(200);
        assertHistoryUnavailable("PENDING");

        String memberPath = classPath + "/members/" + memberId;
        assertThat(send("POST", memberPath + "/reject", null, tutorId).statusCode()).isEqualTo(200);
        assertHistoryUnavailable("REJECTED");

        assertThat(send("POST", classPath + "/join-requests", null, student1Id).statusCode()).isEqualTo(200);
        assertThat(send("POST", memberPath + "/approve", null, tutorId).statusCode()).isEqualTo(200);
        assertThat(history(student1Id, "", 2, 1)).isEqualTo(original);
    }

    @ParameterizedTest
    @ValueSource(strings = {"chapter", "lesson", "quiz activity", "assignment activity"})
    void historyFollowsVisibilityAtEachLevelAndRestoresRecordsAfterPublishing(String level) throws Exception {
        seedHistory();
        JsonNode original = history(student1Id, "?class_id=" + classId, 2, 1);
        String resource = switch (level) {
            case "chapter" -> "/chapters/" + chapterId;
            case "lesson" -> "/lessons/" + lessonId;
            case "quiz activity" -> "/activities/" + quizActivityId;
            case "assignment activity" -> "/activities/" + assignmentActivityId;
            default -> throw new AssertionError(level);
        };
        assertThat(send("PATCH", "/api/v1" + resource, "{\"status\":\"HIDDEN\"}", tutorId).statusCode()).isEqualTo(200);

        int quizzes = level.equals("assignment activity") ? 1 : 0;
        int assignments = level.equals("quiz activity") ? 1 : 0;
        JsonNode combined = history(student1Id, "?size=1", quizzes + assignments, quizzes + assignments);
        assertThat(combined.size()).isEqualTo(quizzes + assignments);
        if (quizzes + assignments > 0) {
            assertThat(combined.get(0).get("type").asText()).isEqualTo(quizzes == 1 ? "QUIZ" : "ASSIGNMENT");
        }
        assertThat(history(student1Id, "?type=QUIZ", quizzes, quizzes).size()).isEqualTo(quizzes);
        assertThat(history(student1Id, "?type=ASSIGNMENT", assignments, assignments).size()).isEqualTo(assignments);

        assertThat(send("PATCH", "/api/v1" + resource, "{\"status\":\"PUBLISHED\"}", tutorId).statusCode()).isEqualTo(200);
        assertThat(history(student1Id, "?class_id=" + classId, 2, 1)).isEqualTo(original);
    }

    private void seedHistory() throws Exception {
        startAnswerAndSubmit(student1Id, correctOptionId);
        uploadAssignment(student1Id, "retained.txt", "Retained solution");
    }

    private void assertHistoryUnavailable(String membershipStatus) throws Exception {
        assertThat(db.queryForObject("SELECT status FROM class_member WHERE class_id = ? AND student_id = ?",
                String.class, classId, student1Id)).isEqualTo(membershipStatus);
        assertThat(history(student1Id, "", 0, 0).size()).isZero();
        assertThat(history(student1Id, "?class_id=" + classId + "&type=QUIZ", 0, 0).size()).isZero();
        assertThat(history(student1Id, "?class_id=" + classId + "&type=ASSIGNMENT", 0, 0).size()).isZero();
    }

    private JsonNode history(UUID studentId, String query, long totalItems, int totalPages) throws Exception {
        var response = send("GET", "/api/v1/me/assessment-history" + query, null, studentId);
        assertThat(response.statusCode()).as(response.body()).isEqualTo(200);
        JsonNode page = mapper.readTree(response.body());
        assertThat(page.get("total_items").asLong()).isEqualTo(totalItems);
        assertThat(page.get("total_pages").asInt()).isEqualTo(totalPages);
        return page.get("items");
    }

    private UUID startAnswerAndSubmit(UUID studentId, UUID optionId) throws Exception {
        var started = send("POST", "/api/v1/quizzes/" + quizId + "/attempts", null, studentId);
        assertThat(started.statusCode()).isIn(200, 201);
        UUID attemptId = UUID.fromString(mapper.readTree(started.body()).get("attempt_id").asText());
        var saved = send("PUT", "/api/v1/quiz-attempts/" + attemptId + "/answers/" + questionId,
                "{\"selected_option_ids\":[\"" + optionId + "\"]}", studentId);
        assertThat(saved.statusCode()).isEqualTo(204);
        var submitted = send("POST", "/api/v1/quiz-attempts/" + attemptId + "/submit", null, studentId);
        assertThat(submitted.statusCode()).isEqualTo(200);
        return attemptId;
    }

    private UUID uploadAssignment(UUID studentId, String fileName, String content) throws Exception {
        String boundary = "----WorkstreamB" + UUID.randomUUID();
        String payload = "--" + boundary + "\r\n"
                + "Content-Disposition: form-data; name=\"file\"; filename=\"" + fileName + "\"\r\n"
                + "Content-Type: text/plain\r\n\r\n"
                + content + "\r\n"
                + "--" + boundary + "--\r\n";
        var claims = JWT.claims();
        claims.put("sub", studentId.toString());
        var req = HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/api/v1/assignments/" + assignmentId + "/submission"))
                .header("Authorization", "Bearer " + JWT.token(claims))
                .header("Content-Type", "multipart/form-data; boundary=" + boundary)
                .PUT(HttpRequest.BodyPublishers.ofString(payload, StandardCharsets.UTF_8))
                .build();
        try (var http = HttpClient.newHttpClient()) {
            var res = http.send(req, HttpResponse.BodyHandlers.ofString());
            assertThat(res.statusCode()).as(res.body()).isIn(200, 201);
            return UUID.fromString(mapper.readTree(res.body()).get("submission_id").asText());
        }
    }

    private UUID seedUser(String name, String email, String role) {
        UUID id = UUID.randomUUID();
        db.update(
                "INSERT INTO lms_user_access(user_id, full_name, email, lms_role, access_status) VALUES (?, ?, ?, ?, 'ACTIVE')",
                id, name, email, role);
        return id;
    }

    private UUID seedClass() {
        UUID id = UUID.randomUUID();
        db.update(
                "INSERT INTO class(class_id, tutor_id, class_code, title, max_capacity, enrollment_policy, status) "
                        + "VALUES (?, ?, ?, 'Workstream B Course', 30, 'OPEN', 'ACTIVE')",
                id, tutorId, "WB-" + id.toString().substring(0, 6));
        return id;
    }

    private void seedMember(UUID classId, UUID studentId) {
        db.update(
                "INSERT INTO class_member(class_member_id, class_id, student_id, status, joined_at) VALUES (?, ?, ?, 'ACTIVE', NOW())",
                UUID.randomUUID(), classId, studentId);
    }

    private HttpResponse<String> send(String method, String path, String body, UUID userId) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path))
                .header("Content-Type", "application/json");
        if (userId != null) {
            var claims = JWT.claims();
            claims.put("sub", userId.toString());
            builder.header("Authorization", "Bearer " + JWT.token(claims));
        }
        try (var http = HttpClient.newHttpClient()) {
            return http.send(
                    builder.method(method, body == null
                            ? HttpRequest.BodyPublishers.noBody()
                            : HttpRequest.BodyPublishers.ofString(body)).build(),
                    HttpResponse.BodyHandlers.ofString());
        }
    }
}
