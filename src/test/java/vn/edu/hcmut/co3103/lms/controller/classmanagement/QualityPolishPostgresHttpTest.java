package vn.edu.hcmut.co3103.lms.controller.classmanagement;

import org.hibernate.resource.jdbc.spi.StatementInspector;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.hibernate.autoconfigure.HibernatePropertiesCustomizer;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Bean;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import vn.edu.hcmut.co3103.lms.security.jwt.JwtTestSupport;
import vn.edu.hcmut.co3103.lms.service.assessment.QuizAttemptExpiryScheduler;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicLong;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.clearInvocations;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.mockingDetails;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"lms.notifications.reminder-cron=-", "lms.notifications.cleanup-cron=-"})
@MockitoBean(types = QuizAttemptExpiryScheduler.class, enforceOverride = true)
class QualityPolishPostgresHttpTest {
    private static final JwtTestSupport JWT = jwt();
    private static final String SUMMARY = "/tutor/dashboard/summary";

    @MockitoSpyBean JdbcTemplate db;
    @Autowired ObjectMapper mapper;
    @Autowired HttpReadCounter hibernateReads;
    @MockitoSpyBean NamedParameterJdbcTemplate namedJdbc;
    @LocalServerPort int port;

    private final List<UUID> classes = new ArrayList<>();
    private final List<UUID> users = new ArrayList<>();

    @DynamicPropertySource
    static void register(DynamicPropertyRegistry properties) {
        properties.add("spring.security.oauth2.resourceserver.jwt.issuer-uri", () -> JwtTestSupport.ISSUER);
        properties.add("spring.security.oauth2.resourceserver.jwt.jwk-set-uri", JWT::jwksUri);
    }

    @AfterAll
    static void closeJwt() {
        JWT.close();
    }

    @Test
    @SuppressWarnings("unchecked")
    void tutorSummaryCountsOnlyOwnedActiveScopeAndIncludesEligibleDenominator() throws Exception {
        UUID tutor = user("TUTOR", "ACTIVE");
        UUID anotherTutor = user("TUTOR", "ACTIVE");
        UUID student = user("STUDENT", "ACTIVE");
        UUID secondStudent = user("STUDENT", "ACTIVE");
        UUID pending = user("STUDENT", "ACTIVE");
        JsonNode empty = body(get(SUMMARY, tutor));
        for (String key : List.of("active_classes", "archived_classes", "active_enrollments", "pending_requests",
                "assignments_awaiting_grading", "completed_memberships", "eligible_active_memberships")) {
            assertThat(empty.path(key).asLong(-1)).as(key).isZero();
        }

        Course first = course(tutor, "ACTIVE", true);
        Course second = course(tutor, "ACTIVE", false);
        Course archived = course(tutor, "ARCHIVED", true);
        Course otherCourse = course(anotherTutor, "ACTIVE", true);
        UUID firstMember = member(first, student, "ACTIVE");
        UUID incompleteMember = member(first, secondStudent, "ACTIVE");
        member(second, student, "ACTIVE");
        member(first, pending, "PENDING");
        member(archived, pending, "PENDING");
        UUID archivedMember = member(archived, student, "ACTIVE");
        UUID otherMember = member(otherCourse, student, "ACTIVE");
        db.update("INSERT INTO completion_mark(class_member_id,lesson_id) VALUES (?,?)", firstMember, first.lesson());
        assignment(first, firstMember, false);
        assignment(first, incompleteMember, true);
        assignment(archived, archivedMember, false);
        assignment(otherCourse, otherMember, false);

        clearInvocations(namedJdbc);
        hibernateReads.reset();
        JsonNode result = body(get(SUMMARY, tutor));
        assertThat(hibernateReads.reads()).isLessThanOrEqualTo(4);
        verify(namedJdbc).queryForObject(anyString(), any(Map.class), any(RowMapper.class));
        assertThat(result.path("active_classes").asLong()).isEqualTo(2);
        assertThat(result.path("archived_classes").asLong()).isEqualTo(1);
        assertThat(result.path("active_enrollments").asLong()).isEqualTo(3);
        assertThat(result.path("pending_requests").asLong()).isEqualTo(1);
        assertThat(result.path("assignments_awaiting_grading").asLong()).isEqualTo(1);
        assertThat(result.path("completed_memberships").asLong()).isEqualTo(1);
        assertThat(result.path("eligible_active_memberships").asLong()).isEqualTo(2);
        assertThat(body(get(SUMMARY, anotherTutor)).path("active_enrollments").asLong()).isEqualTo(1);
    }

    @Test
    void tutorSummaryUsesVerifiedLocalRoleAndRejectsOtherCallers() throws Exception {
        assertThat(get(SUMMARY, null).statusCode()).isEqualTo(401);
        for (UUID user : List.of(user("TUTOR", "SUSPENDED"), UUID.randomUUID(),
                user("STUDENT", "ACTIVE"), user("ADMINISTRATOR", "ACTIVE"))) {
            assertThat(get(SUMMARY, user).statusCode()).isEqualTo(403);
        }
    }

    @ParameterizedTest
    @ValueSource(ints = {1, 10, 50})
    void authorizedAssessmentAndClassReadsKeepBoundedSQL(int size) throws Exception {
        UUID student = user("STUDENT", "ACTIVE");
        Course first = null;
        UUID firstMember = null;
        for (int i = 0; i < size; i++) {
            Course course = course(user("TUTOR", "ACTIVE"), "ACTIVE", true);
            UUID member = member(course, student, "ACTIVE");
            if (i == 0) {
                first = course;
                firstMember = member;
            }
        }
        UUID activity = UUID.randomUUID();
        UUID quiz = UUID.randomUUID();
        db.update("INSERT INTO activity(activity_id,lesson_id,title,activity_type,sequence_order) VALUES(?,?,'Quiz','QUIZ',0)",
                activity, first.lesson());
        db.update("INSERT INTO quiz(quiz_id,activity_id,time_limit_minutes,deadline) VALUES(?,?,60,now()+interval '1 day')", quiz, activity);
        UUID attempt = UUID.randomUUID();
        db.update("""
                INSERT INTO quiz_attempt(attempt_id,quiz_id,class_member_id,attempt_number,status,submitted_at,graded_at,score)
                VALUES(?,?,?,1,'SUBMITTED',now(),now(),0)
                """, attempt, quiz, firstMember);
        UUID firstOption = null;
        for (int index = 0; index < size; index++) {
            UUID question = UUID.randomUUID();
            UUID option = UUID.randomUUID();
            if (index == 0) firstOption = option;
            db.update("""
                    INSERT INTO question(question_id,quiz_id,question_type,content,points_awarded,order_index)
                    VALUES(?,?,'MCQ_SINGLE','Choose one',1,?)
                    """, question, quiz, index);
            db.update("INSERT INTO question_option(option_id,question_id,content,is_correct,order_index) VALUES(?,?,'Choice',false,0)",
                    option, question);
            UUID answer = UUID.randomUUID();
            db.update("INSERT INTO attempt_answer(answer_id,attempt_id,question_id,is_correct,points_earned) VALUES(?,?,?,false,0)",
                    answer, attempt, question);
            db.update("INSERT INTO attempt_answer_option(answer_id,option_id) VALUES(?,?)", answer, option);
        }

        assertThat(bounded("/me/classes?size=" + size, student, 7).path("total_items").asInt()).isEqualTo(size);
        var state = bounded("/quiz-attempts/" + attempt, student, 15).path("questions");
        assertThat(state.size()).isEqualTo(size);
        assertThat(state.get(0).path("selected_option_ids").get(0).asText()).isEqualTo(firstOption.toString());
        assertThat(state.get(0).path("options").get(0).has("is_correct")).isFalse();
        var result = bounded("/quiz-attempts/" + attempt + "/result", student, 16);
        assertThat(result.path("score").asInt(-1)).isZero();
        assertThat(result.path("questions").size()).isEqualTo(size);
        assertThat(result.path("questions").get(0).path("selected_option_ids").get(0).asText()).isEqualTo(firstOption.toString());
        clearInvocations(db);
        assertThat(bounded("/me/assessment-history?class_id=" + first.id(), student, 2).path("total_items").asInt()).isEqualTo(1);
        var calls = mockingDetails(db).getInvocations().stream()
                .filter(call -> call.getMethod().isVarArgs())
                .filter(call -> call.getArgument(0) instanceof String sql && sql.contains(") history"))
                .toList();
        // Count the typed entry points. JdbcTemplate delegates internally through additional overloads.
        assertThat(calls.stream().filter(call -> call.getMethod().getName().equals("queryForObject") &&
                call.getMethod().getParameterTypes()[1] == Class.class).count()).isEqualTo(1);
        assertThat(calls.stream().filter(call -> call.getMethod().getName().equals("query") &&
                call.getMethod().getParameterTypes()[1] == RowMapper.class &&
                call.<String>getArgument(0).startsWith("SELECT *")).count()).isEqualTo(1);
    }

    private JsonNode bounded(String path, UUID caller, long limit) throws Exception {
        hibernateReads.reset();
        JsonNode json = body(get(path, caller));
        assertThat(hibernateReads.reads()).as(path).isLessThanOrEqualTo(limit);
        return json;
    }

    @TestConfiguration(proxyBeanMethods = false)
    static class ReadCounterConfiguration {
        @Bean
        HttpReadCounter httpReadCounter() {
            return new HttpReadCounter();
        }

        @Bean
        HibernatePropertiesCustomizer statementInspector(HttpReadCounter counter) {
            return properties -> properties.put("hibernate.session_factory.statement_inspector", counter);
        }
    }

    static final class HttpReadCounter implements StatementInspector {
        private final AtomicLong readCount = new AtomicLong();

        @Override
        public String inspect(String sql) {
            // This inspector belongs to this test context. Fixture setup and scheduled work run off Tomcat threads.
            if (Thread.currentThread().getName().startsWith("http-nio-") &&
                    sql.stripLeading().regionMatches(true, 0, "select ", 0, "select ".length())) {
                readCount.incrementAndGet();
            }
            return sql;
        }

        void reset() {
            readCount.set(0);
        }

        long reads() {
            return readCount.get();
        }
    }

    private UUID user(String role, String access) {
        UUID id = UUID.randomUUID();
        db.update("INSERT INTO lms_user_access(user_id,full_name,email,lms_role,access_status) VALUES (?,'Fixture',?,?,?)",
                id, id + "@example.test", role, access);
        users.add(id);
        return id;
    }

    private Course course(UUID tutor, String status, boolean published) {
        Course course = new Course(UUID.randomUUID(), UUID.randomUUID());
        db.update("INSERT INTO class(class_id,tutor_id,class_code,title,enrollment_policy,status) VALUES(?,?,?,'Fixture','OPEN',?)",
                course.id(), tutor, "QP-" + course.id().toString().substring(0, 14), status);
        classes.add(course.id());
        UUID chapter = UUID.randomUUID();
        db.update("INSERT INTO chapter(chapter_id,class_id,title,sequence_order) VALUES(?,?,'Chapter',0)", chapter, course.id());
        db.update("INSERT INTO lesson(lesson_id,chapter_id,title,sequence_order,status) VALUES(?,?,'Lesson',0,?)",
                course.lesson(), chapter, published ? "PUBLISHED" : "HIDDEN");
        return course;
    }

    private UUID member(Course course, UUID student, String status) {
        UUID id = UUID.randomUUID();
        db.update("INSERT INTO class_member(class_member_id,class_id,student_id,status) VALUES(?,?,?,?)", id, course.id(), student, status);
        return id;
    }

    private void assignment(Course course, UUID member, boolean graded) {
        UUID activity = UUID.randomUUID();
        UUID assignment = UUID.randomUUID();
        db.update("INSERT INTO activity(activity_id,lesson_id,title,activity_type,sequence_order) VALUES(?,?,'Assignment','ASSIGNMENT',1)", activity, course.lesson());
        db.update("INSERT INTO assignment(assignment_id,activity_id,deadline,allow_late,allowed_file_types,max_file_size_mb) VALUES(?,?,now(),true,'txt',1)", assignment, activity);
        db.update("""
                INSERT INTO submission(assignment_id,class_member_id,file_name,storage_path,mime_type,size_bytes)
                VALUES(?,?,'fixture.txt','unused','text/plain',1)
                """, assignment, member);
        if (graded) {
            db.update("""
                    UPDATE submission SET status='GRADED', score=0, graded_at=now(),
                        graded_by=(SELECT tutor_id FROM class WHERE class_id=?)
                    WHERE assignment_id=?
                    """, course.id(), assignment);
        }
    }

    @AfterEach
    void cleanFixtureRows() {
        for (UUID id : classes) {
            String members = "SELECT class_member_id FROM class_member WHERE class_id=?";
            db.update("DELETE FROM completion_mark WHERE class_member_id IN (" + members + ")", id);
            db.update("DELETE FROM submission WHERE class_member_id IN (" + members + ")", id);
            db.update("DELETE FROM attempt_answer WHERE attempt_id IN (SELECT attempt_id FROM quiz_attempt WHERE class_member_id IN (" + members + "))", id);
            db.update("DELETE FROM quiz_attempt WHERE class_member_id IN (" + members + ")", id);
            String activities = "SELECT a.activity_id FROM activity a JOIN lesson l USING(lesson_id) JOIN chapter ch USING(chapter_id) WHERE ch.class_id=?";
            db.update("DELETE FROM question_option WHERE question_id IN (SELECT question_id FROM question JOIN quiz USING(quiz_id) WHERE activity_id IN (" + activities + "))", id);
            db.update("DELETE FROM question WHERE quiz_id IN (SELECT quiz_id FROM quiz WHERE activity_id IN (" + activities + "))", id);
            db.update("DELETE FROM quiz WHERE activity_id IN (" + activities + ")", id);
            db.update("DELETE FROM assignment WHERE activity_id IN (" + activities + ")", id);
            db.update("DELETE FROM activity WHERE activity_id IN (" + activities + ")", id);
            db.update("DELETE FROM lesson WHERE chapter_id IN (SELECT chapter_id FROM chapter WHERE class_id=?)", id);
            db.update("DELETE FROM chapter WHERE class_id=?", id);
            db.update("DELETE FROM class_member WHERE class_id=?", id);
            db.update("DELETE FROM class WHERE class_id=?", id);
        }
        for (UUID user : users) db.update("DELETE FROM lms_user_access WHERE user_id=?", user);
    }

    private JsonNode body(HttpResponse<String> response) throws Exception {
        assertThat(response.statusCode()).as(response.body()).isEqualTo(200);
        return mapper.readTree(response.body());
    }

    private HttpResponse<String> get(String path, UUID subject) throws Exception {
        var request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + "/api/v1" + path)).GET();
        if (subject != null) {
            var claims = JWT.claims();
            long now = Instant.now().getEpochSecond();
            claims.put("sub", subject.toString());
            claims.put("iat", now - 10);
            claims.put("exp", now + 300);
            request.header("Authorization", "Bearer " + JWT.token(claims));
        }
        try (var client = HttpClient.newHttpClient()) {
            return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        }
    }

    private static JwtTestSupport jwt() {
        try {
            return new JwtTestSupport();
        } catch (Exception exception) {
            throw new ExceptionInInitializerError(exception);
        }
    }

    private record Course(UUID id, UUID lesson) {}
}
