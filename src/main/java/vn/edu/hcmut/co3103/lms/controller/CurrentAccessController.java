package vn.edu.hcmut.co3103.lms.controller;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.domain.AccessStatus;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.dto.response.CurrentAccessResponse;
import vn.edu.hcmut.co3103.lms.repository.LmsUserAccessRepository;

import java.util.UUID;

/**
 * Caller-scoped read-only endpoint returning the authenticated identity's authoritative local LMS
 * access state (ACTIVE with role, SUSPENDED without role, or UNPROVISIONED).
 * Never provisions local access and never derives LMS roles from JWT claims.
 */
@RestController
@RequestMapping(value = "/api/v1/me/access", produces = MediaType.APPLICATION_JSON_VALUE)
public class CurrentAccessController {

    private final LmsUserAccessRepository userAccessRepository;

    public CurrentAccessController(LmsUserAccessRepository userAccessRepository) {
        this.userAccessRepository = userAccessRepository;
    }

    @GetMapping
    @Transactional(readOnly = true)
    public CurrentAccessResponse getCurrentAccess(@AuthenticationPrincipal Jwt jwt) {
        UUID userId = parseUserId(jwt);
        return userAccessRepository.findById(userId)
                .map(CurrentAccessController::toResponse)
                .orElseGet(() -> CurrentAccessResponse.unprovisioned(userId));
    }

    private static CurrentAccessResponse toResponse(LmsUserAccess access) {
        if (access.getAccessStatus() == AccessStatus.ACTIVE) {
            return CurrentAccessResponse.active(access.getUserId(), access.getLmsRole().name());
        }
        return CurrentAccessResponse.suspended(access.getUserId());
    }

    private static UUID parseUserId(Jwt jwt) {
        if (jwt == null || jwt.getSubject() == null) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED");
        }
        try {
            return UUID.fromString(jwt.getSubject());
        } catch (IllegalArgumentException invalid) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "UNAUTHORIZED");
        }
    }
}
