package vn.edu.hcmut.co3103.lms.controller.assessment;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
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
import tools.jackson.databind.ObjectMapper;
import vn.edu.hcmut.co3103.lms.security.jwt.JwtTestSupport;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Clock;
import java.time.OffsetDateTime;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * Verifies F15 archived-class write rejection (409 CLASS_ARCHIVED) across quiz settings,
 * quiz questions, chapters, and confirms restore-to-ACTIVE remains permitted.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(ArchivedClassEnforcementPostgresHttpTest.Clocks.class)
class ArchivedClassEnforcementPostgresHttpTest {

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

    UUID tutorId, classId, chapterId, lessonId, quizActivityId, quizId, questionId;

    @BeforeEach
    void setUp() {
        tutorId = UUID.randomUUID();
        db.update(
                "INSERT INTO lms_user_access(user_id, full_name, email, lms_role, access_status) VALUES (?, 'Tutor Arch', ?, 'TUTOR', 'ACTIVE')",
                tutorId, tutorId + "@example.test");

        classId = UUID.randomUUID();
        db.update(
                "INSERT INTO class(class_id, tutor_id, class_code, title, max_capacity, enrollment_policy, status) "
                        + "VALUES (?, ?, ?, 'Archived Legacy', 30, 'OPEN', 'ARCHIVED')",
                classId, tutorId, "AR-" + classId.toString().substring(0, 6));

        chapterId = UUID.randomUUID();
        db.update("INSERT INTO chapter(chapter_id, class_id, title, sequence_order, status) VALUES (?, ?, 'Ch 1', 0, 'PUBLISHED')",
                chapterId, classId);

        lessonId = UUID.randomUUID();
        db.update("INSERT INTO lesson(lesson_id, chapter_id, title, estimated_duration, sequence_order, status) VALUES (?, ?, 'L 1', 15, 0, 'PUBLISHED')",
                lessonId, chapterId);

        quizActivityId = UUID.randomUUID();
        db.update("INSERT INTO activity(activity_id, lesson_id, title, activity_type, sequence_order, status) VALUES (?, ?, 'Q 1', 'QUIZ', 0, 'PUBLISHED')",
                quizActivityId, lessonId);

        quizId = UUID.randomUUID();
        db.update("INSERT INTO quiz(quiz_id, activity_id, time_limit_minutes, attempts_allowed, grading_method, deadline) VALUES (?, ?, 15, 1, 'HIGHEST', ?)",
                quizId, quizActivityId, OffsetDateTime.now().plusDays(2));

        questionId = UUID.randomUUID();
        db.update("INSERT INTO question(question_id, quiz_id, question_type, content, points_awarded, points_deducted, order_index) VALUES (?, ?, 'MCQ_SINGLE', 'Q?', 1, 0, 0)",
                questionId, quizId);
    }

    @AfterEach
    void tearDown() {
        db.update("DELETE FROM question_option WHERE question_id = ?", questionId);
        db.update("DELETE FROM question WHERE quiz_id = ?", quizId);
        db.update("DELETE FROM quiz WHERE quiz_id = ?", quizId);
        db.update("DELETE FROM activity WHERE lesson_id = ?", lessonId);
        db.update("DELETE FROM lesson WHERE chapter_id = ?", chapterId);
        db.update("DELETE FROM chapter WHERE class_id = ?", classId);
        db.update("DELETE FROM class WHERE class_id = ?", classId);
        db.update("DELETE FROM lms_user_access WHERE user_id = ?", tutorId);
    }

    @Test
    void archivedClassRejectsQuizAndContentWritesWith409AndAllowsRestoreToActive() throws Exception {
        var chapterWrite = send("POST", "/api/v1/classes/" + classId + "/chapters", "{\"title\":\"Blocked\",\"sequence_order\":1}", tutorId);
        assertThat(chapterWrite.statusCode()).isEqualTo(409);
        assertThat(mapper.readTree(chapterWrite.body()).get("code").asText()).isEqualTo("CLASS_ARCHIVED");

        var quizSettingsWrite = send("PATCH", "/api/v1/activities/" + quizActivityId + "/quiz", "{\"time_limit_minutes\":25}", tutorId);
        assertThat(quizSettingsWrite.statusCode()).isEqualTo(409);
        assertThat(mapper.readTree(quizSettingsWrite.body()).get("code").asText()).isEqualTo("CLASS_ARCHIVED");

        var questionUpdate = send("PATCH", "/api/v1/questions/" + questionId, "{\"content\":\"Edited?\"}", tutorId);
        assertThat(questionUpdate.statusCode()).isEqualTo(409);
        assertThat(mapper.readTree(questionUpdate.body()).get("code").asText()).isEqualTo("CLASS_ARCHIVED");

        var questionDelete = send("DELETE", "/api/v1/questions/" + questionId, null, tutorId);
        assertThat(questionDelete.statusCode()).isEqualTo(409);
        assertThat(mapper.readTree(questionDelete.body()).get("code").asText()).isEqualTo("CLASS_ARCHIVED");

        // Restore to ACTIVE remains permitted
        var restore = send("PATCH", "/api/v1/classes/" + classId, "{\"status\":\"ACTIVE\"}", tutorId);
        assertThat(restore.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(restore.body()).get("status").asText()).isEqualTo("ACTIVE");

        // After restore, quiz settings update succeeds
        var activeQuizWrite = send("PATCH", "/api/v1/activities/" + quizActivityId + "/quiz", "{\"time_limit_minutes\":25}", tutorId);
        assertThat(activeQuizWrite.statusCode()).isEqualTo(200);
    }

    private HttpResponse<String> send(String method, String path, String body, UUID userId) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path))
                .header("Content-Type", "application/json");
        var claims = JWT.claims();
        claims.put("sub", userId.toString());
        builder.header("Authorization", "Bearer " + JWT.token(claims));
        try (var http = HttpClient.newHttpClient()) {
            return http.send(
                    builder.method(method, body == null
                            ? HttpRequest.BodyPublishers.noBody()
                            : HttpRequest.BodyPublishers.ofString(body)).build(),
                    HttpResponse.BodyHandlers.ofString());
        }
    }
}
