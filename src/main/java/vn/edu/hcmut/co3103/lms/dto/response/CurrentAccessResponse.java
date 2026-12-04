package vn.edu.hcmut.co3103.lms.dto.response;

import com.fasterxml.jackson.annotation.JsonProperty;

import java.util.UUID;

/**
 * Caller-scoped authoritative LMS local access projection for workspace entry (F01).
 * Never exposes another user's record or grants a role for non-active accounts.
 */
public record CurrentAccessResponse(
        @JsonProperty("user_id") UUID userId,
        boolean provisioned,
        @JsonProperty("access_status") String accessStatus,
        @JsonProperty("lms_role") String lmsRole
) {
    public static CurrentAccessResponse active(UUID userId, String lmsRole) {
        return new CurrentAccessResponse(userId, true, "ACTIVE", lmsRole);
    }

    public static CurrentAccessResponse suspended(UUID userId) {
        return new CurrentAccessResponse(userId, true, "SUSPENDED", null);
    }

    public static CurrentAccessResponse unprovisioned(UUID userId) {
        return new CurrentAccessResponse(userId, false, "UNPROVISIONED", null);
    }
}
