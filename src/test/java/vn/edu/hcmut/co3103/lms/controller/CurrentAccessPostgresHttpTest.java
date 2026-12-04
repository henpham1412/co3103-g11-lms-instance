package vn.edu.hcmut.co3103.lms.controller;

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
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(CurrentAccessPostgresHttpTest.Clocks.class)
class CurrentAccessPostgresHttpTest {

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

    final List<UUID> users = new ArrayList<>();

    @BeforeEach
    void verifyPostgres() {
        assertThat(db.queryForObject("SELECT version()", String.class)).contains("PostgreSQL 18");
    }

    @AfterEach
    void cleanup() {
        for (UUID id : users) {
            db.update("DELETE FROM lms_user_access WHERE user_id = ?", id);
        }
        users.clear();
    }

    @Test
    void rejectsUnauthenticatedRequestWith401() throws Exception {
        var response = send("GET", "/api/v1/me/access", null, null);
        assertThat(response.statusCode()).isEqualTo(401);
        assertThat(mapper.readTree(response.body()).get("code").asText()).isEqualTo("UNAUTHORIZED");
    }

    @Test
    void returnsAuthoritativeRoleForActiveUsersIgnoringForgedJwtRoleClaim() throws Exception {
        UUID student = seedUser("STUDENT", "ACTIVE");
        UUID tutor = seedUser("TUTOR", "ACTIVE");
        UUID admin = seedUser("ADMINISTRATOR", "ACTIVE");

        var studentRes = send("GET", "/api/v1/me/access", student, "ADMINISTRATOR");
        assertThat(studentRes.statusCode()).isEqualTo(200);
        var studentJson = mapper.readTree(studentRes.body());
        assertThat(studentJson.get("user_id").asText()).isEqualTo(student.toString());
        assertThat(studentJson.get("provisioned").asBoolean()).isTrue();
        assertThat(studentJson.get("access_status").asText()).isEqualTo("ACTIVE");
        assertThat(studentJson.get("lms_role").asText()).isEqualTo("STUDENT");

        var tutorRes = send("GET", "/api/v1/me/access", tutor, "STUDENT");
        assertThat(tutorRes.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(tutorRes.body()).get("lms_role").asText()).isEqualTo("TUTOR");

        var adminRes = send("GET", "/api/v1/me/access", admin, "USER");
        assertThat(adminRes.statusCode()).isEqualTo(200);
        assertThat(mapper.readTree(adminRes.body()).get("lms_role").asText()).isEqualTo("ADMINISTRATOR");
    }

    @Test
    void distinguishesSuspendedAndUnprovisionedWithoutGrantingRolesOrAutoProvisioning() throws Exception {
        UUID suspended = seedUser("STUDENT", "SUSPENDED");
        UUID unprovisioned = UUID.randomUUID();

        var suspendedRes = send("GET", "/api/v1/me/access", suspended, "STUDENT");
        assertThat(suspendedRes.statusCode()).isEqualTo(200);
        var suspendedJson = mapper.readTree(suspendedRes.body());
        assertThat(suspendedJson.get("user_id").asText()).isEqualTo(suspended.toString());
        assertThat(suspendedJson.get("provisioned").asBoolean()).isTrue();
        assertThat(suspendedJson.get("access_status").asText()).isEqualTo("SUSPENDED");
        assertThat(suspendedJson.get("lms_role").isNull()).isTrue();
        assertThat(db.queryForObject("SELECT last_login_at FROM lms_user_access WHERE user_id = ?", Object.class, suspended)).isNull();
        // Suspended users must still be rejected on ordinary LMS endpoints
        assertThat(send("GET", "/api/v1/classes", suspended, "STUDENT").statusCode()).isEqualTo(403);
        assertThat(send("POST", "/api/v1/me/access", suspended, "STUDENT").statusCode()).isEqualTo(403);

        var unprovRes = send("GET", "/api/v1/me/access", unprovisioned, "ADMINISTRATOR");
        assertThat(unprovRes.statusCode()).isEqualTo(200);
        var unprovJson = mapper.readTree(unprovRes.body());
        assertThat(unprovJson.get("user_id").asText()).isEqualTo(unprovisioned.toString());
        assertThat(unprovJson.get("provisioned").asBoolean()).isFalse();
        assertThat(unprovJson.get("access_status").asText()).isEqualTo("UNPROVISIONED");
        assertThat(unprovJson.get("lms_role").isNull()).isTrue();
        assertThat(db.queryForObject("SELECT COUNT(*) FROM lms_user_access WHERE user_id = ?", Integer.class, unprovisioned)).isZero();
        // Unprovisioned users must still be rejected on ordinary LMS endpoints
        assertThat(send("GET", "/api/v1/classes", unprovisioned, "ADMINISTRATOR").statusCode()).isEqualTo(403);
    }

    private UUID seedUser(String role, String status) {
        UUID id = UUID.randomUUID();
        users.add(id);
        db.update(
                "INSERT INTO lms_user_access(user_id, full_name, email, lms_role, access_status) VALUES (?, ?, ?, ?, ?)",
                id, "Access User", id + "@example.test", role, status
        );
        return id;
    }

    private HttpResponse<String> send(String method, String path, UUID userId, String forgedRole) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path))
                .header("Accept", "application/json");
        if (userId != null) {
            var claims = JWT.claims();
            claims.put("sub", userId.toString());
            if (forgedRole != null) {
                claims.put("role", forgedRole);
            }
            builder.header("Authorization", "Bearer " + JWT.token(claims));
        }
        try (var http = HttpClient.newHttpClient()) {
            return http.send(builder.method(method, HttpRequest.BodyPublishers.noBody()).build(),
                    HttpResponse.BodyHandlers.ofString());
        }
    }
}
