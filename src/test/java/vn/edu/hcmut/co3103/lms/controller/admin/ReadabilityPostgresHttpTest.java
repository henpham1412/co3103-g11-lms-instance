package vn.edu.hcmut.co3103.lms.controller.admin;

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
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import vn.edu.hcmut.co3103.lms.security.jwt.JwtTestSupport;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Clock;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * PostgreSQL HTTP regression tests for Workstream C:
 * F13 (Tutor active/pending roster readability + name/email search + owner isolation),
 * F16 (Admin Content Reports list/detail readability while preserving UUIDs),
 * F17 (Admin Audit Logs actor/entity readability + details allowlist).
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(ReadabilityPostgresHttpTest.Clocks.class)
class ReadabilityPostgresHttpTest {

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

    UUID adminId, tutorId, otherTutorId, activeStudentId, pendingStudentId;
    UUID classId, discussionId, reportId;

    @BeforeEach
    void setUp() {
        assertThat(db.queryForObject("SELECT version()", String.class)).contains("PostgreSQL 18");
        adminId = seedUser("Admin Ada", "admin-wc@example.test", "ADMINISTRATOR");
        tutorId = seedUser("Tutor Bob", "bob-wc@example.test", "TUTOR");
        otherTutorId = seedUser("Tutor Eve", "eve-wc@example.test", "TUTOR");
        activeStudentId = seedUser("Clara Active", "clara.active@example.test", "STUDENT");
        pendingStudentId = seedUser("David Pending", "david.pending@example.test", "STUDENT");

        classId = UUID.randomUUID();
        db.update(
                "INSERT INTO class(class_id, tutor_id, class_code, title, max_capacity, enrollment_policy, status) "
                        + "VALUES (?, ?, ?, 'Fresh Course 201', 30, 'APPROVAL_REQUIRED', 'ACTIVE')",
                classId, tutorId, "WC-" + classId.toString().substring(0, 6));
        db.update(
                "INSERT INTO class_member(class_member_id, class_id, student_id, status, joined_at) VALUES (?, ?, ?, 'ACTIVE', NOW())",
                UUID.randomUUID(), classId, activeStudentId);
        db.update(
                "INSERT INTO class_member(class_member_id, class_id, student_id, status, requested_at) VALUES (?, ?, ?, 'PENDING', NOW())",
                UUID.randomUUID(), classId, pendingStudentId);

        discussionId = UUID.randomUUID();
        db.update(
                "INSERT INTO discussion(discussion_id, class_id, author_id, title, content, created_at, updated_at) "
                        + "VALUES (?, ?, ?, 'Question about Lab 1', 'Need help with loops', NOW(), NOW())",
                discussionId, classId, activeStudentId);

        reportId = UUID.randomUUID();
        db.update(
                "INSERT INTO content_report(report_id, reporter_id, content_type, content_id, reason, description, status, created_at) "
                        + "VALUES (?, ?, 'DISCUSSION', ?, 'SPAM', 'Off topic spam', 'PENDING', NOW())",
                reportId, tutorId, discussionId);
    }

    @AfterEach
    void tearDown() {
        db.update("DELETE FROM audit_logs WHERE actor_id = ?", adminId);
        db.update("DELETE FROM content_report WHERE report_id = ?", reportId);
        db.update("DELETE FROM discussion WHERE discussion_id = ?", discussionId);
        db.update("DELETE FROM class_member WHERE class_id = ?", classId);
        db.update("DELETE FROM class WHERE class_id = ?", classId);
        for (UUID id : new UUID[]{adminId, tutorId, otherTutorId, activeStudentId, pendingStudentId}) {
            if (id != null) {
                db.update("DELETE FROM lms_user_access WHERE user_id = ?", id);
            }
        }
    }

    @Test
    void rosterReportsAndAuditLogsExposeReadableLabelsWhilePreservingUuidsAndBoundaries() throws Exception {
        // F13: Active and Pending roster include full_name and email; search works across both; other tutor gets 403
        var activeRes = send("GET", "/api/v1/classes/" + classId + "/members?status=ACTIVE&q=clara", null, tutorId);
        assertThat(activeRes.statusCode()).isEqualTo(200);
        JsonNode activeItems = mapper.readTree(activeRes.body()).get("items");
        assertThat(activeItems.size()).isEqualTo(1);
        assertThat(activeItems.get(0).get("full_name").asText()).isEqualTo("Clara Active");
        assertThat(activeItems.get(0).get("email").asText()).isEqualTo("clara.active@example.test");

        var pendingRes = send("GET", "/api/v1/classes/" + classId + "/members?status=PENDING&q=david.pending", null, tutorId);
        assertThat(pendingRes.statusCode()).isEqualTo(200);
        JsonNode pendingItems = mapper.readTree(pendingRes.body()).get("items");
        assertThat(pendingItems.size()).isEqualTo(1);
        assertThat(pendingItems.get(0).get("full_name").asText()).isEqualTo("David Pending");
        assertThat(pendingItems.get(0).get("email").asText()).isEqualTo("david.pending@example.test");

        // Wildcard metacharacter '%' must match literally (not match all rows)
        var wildcardRes = send("GET", "/api/v1/classes/" + classId + "/members?status=ACTIVE&q=%25", null, tutorId);
        assertThat(wildcardRes.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(wildcardRes.body()).get("items").size()).isZero();

        // Ownership isolation: non-owning tutor cannot read roster
        assertThat(send("GET", "/api/v1/classes/" + classId + "/members", null, otherTutorId).statusCode()).isEqualTo(403);

        // F16: Content Report list and detail expose readable target_title, class_title, reporter_name, author_name
        var reportListRes = send("GET", "/api/v1/admin/content-reports?status=PENDING&page=1&size=20", null, adminId);
        assertThat(reportListRes.statusCode()).isEqualTo(200);
        JsonNode listed = null;
        for (JsonNode item : mapper.readTree(reportListRes.body()).get("items")) {
            if (reportId.toString().equals(item.get("report_id").asText())) {
                listed = item;
                break;
            }
        }
        assertThat(listed).isNotNull();
        assertThat(listed.get("target_title").asText()).isEqualTo("Question about Lab 1");
        assertThat(listed.get("class_title").asText()).isEqualTo("Fresh Course 201");
        assertThat(listed.get("reporter_name").asText()).isEqualTo("Tutor Bob");
        assertThat(listed.get("reporter_id").asText()).isEqualTo(tutorId.toString());

        var reportDetailRes = send("GET", "/api/v1/admin/content-reports/" + reportId, null, adminId);
        assertThat(reportDetailRes.statusCode()).isEqualTo(200);
        JsonNode detail = mapper.readTree(reportDetailRes.body());
        assertThat(detail.get("target").get("author_name").asText()).isEqualTo("Clara Active");
        assertThat(detail.get("target").get("class_title").asText()).isEqualTo("Fresh Course 201");

        // Review the report -> creates audit log with actor_name and entity_label
        var reviewRes = send("PATCH", "/api/v1/admin/content-reports/" + reportId, "{\"status\":\"RESOLVED\"}", adminId);
        assertThat(reviewRes.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(reviewRes.body()).get("reviewed_by_name").asText()).isEqualTo("Admin Ada");

        // F17: Audit Log list includes actor_name, actor_email, entity_label, labels_are_current=true, and preserves UUIDs/details
        var auditRes = send("GET", "/api/v1/admin/audit-logs?actor_id=" + adminId, null, adminId);
        assertThat(auditRes.statusCode()).isEqualTo(200);
        JsonNode auditItems = mapper.readTree(auditRes.body()).get("items");
        assertThat(auditItems.size()).isEqualTo(1);
        JsonNode audit = auditItems.get(0);
        assertThat(audit.get("actor_id").asText()).isEqualTo(adminId.toString());
        assertThat(audit.get("actor_name").asText()).isEqualTo("Admin Ada");
        assertThat(audit.get("actor_email").asText()).isEqualTo("admin-wc@example.test");
        assertThat(audit.get("entity_id").asText()).isEqualTo(reportId.toString());
        assertThat(audit.get("entity_label").asText()).contains("Content Report");
        assertThat(audit.get("labels_are_current").asBoolean()).isTrue();
        assertThat(audit.get("details").get("before").get("status").asText()).isEqualTo("PENDING");
        assertThat(audit.get("details").get("after").get("status").asText()).isEqualTo("RESOLVED");
    }

    private UUID seedUser(String name, String email, String role) {
        UUID id = UUID.randomUUID();
        db.update(
                "INSERT INTO lms_user_access(user_id, full_name, email, lms_role, access_status) VALUES (?, ?, ?, ?, 'ACTIVE')",
                id, name, email, role);
        return id;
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
