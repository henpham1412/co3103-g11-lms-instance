package vn.edu.hcmut.co3103.lms.dto.response;

import com.fasterxml.jackson.annotation.JsonProperty;
import vn.edu.hcmut.co3103.lms.domain.LmsUserAccess;
import vn.edu.hcmut.co3103.lms.entity.ClassMember;

import java.time.Instant;
import java.util.UUID;

public record ClassMemberResponse(
        @JsonProperty("class_member_id") UUID classMemberId,
        @JsonProperty("class_id") UUID classId,
        @JsonProperty("student_id") UUID studentId,
        @JsonProperty("full_name") String fullName,
        String email,
        String status,
        @JsonProperty("requested_at") Instant requestedAt,
        @JsonProperty("joined_at") Instant joinedAt
) {
    public static ClassMemberResponse from(ClassMember member) {
        return from(member, null);
    }

    public static ClassMemberResponse from(ClassMember member, LmsUserAccess user) {
        return new ClassMemberResponse(
                member.getClassMemberId(),
                member.getClassId(),
                member.getStudentId(),
                user == null ? null : user.getFullName(),
                user == null ? null : user.getEmail(),
                member.getStatus().name(),
                member.getRequestedAt(),
                member.getJoinedAt()
        );
    }
}
