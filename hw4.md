classDiagram
    direction LR

    class User {
        -String userId
        -String studentId
        -String name
        -String email
        -String passwordHash
        -UserRole role
        -DateTime createdAt
        +register() bool
        +login(String email, String rawPassword) bool
        +isOrganizer() bool
    }

    class Activity {
        -String activityId
        -String title
        -String description
        -DateTime eventTime
        -DateTime registrationStart
        -DateTime registrationDeadline
        -int maxQuota
        -int remainingQuota
        -ActivityStatus status
        -DateTime createdAt
        +isWithinDeadline() bool
        +hasAvailableQuota() bool
        +deductQuota() bool
        +releaseQuota() void
        +updateDetails(String title, String desc, int quota) void
    }

    class Registration {
        -String registrationId
        -RegistrationStatus status
        -DateTime registeredAt
        -DateTime cancelledAt
        +cancel(String requestUserId) bool
        +isOwnedBy(String userId) bool
    }

    class UserRole {
        <<enumeration>>
        STUDENT
        ORGANIZER
    }

    class ActivityStatus {
        <<enumeration>>
        DRAFT
        OPEN
        CLOSED
        CANCELLED
    }

    class RegistrationStatus {
        <<enumeration>>
        CONFIRMED
        CANCELLED
    }

    %% 關聯線條與多重性 (Multiplicity)
    User "1" --> "0..*" Activity : 建立與管理 (UC08, UC09)
    User "1" --> "0..*" Registration : 進行報名 (UC03, UC04)
    Activity "1" --> "0..*" Registration : 產生報名紀錄 (UC10)

    %% 列舉依賴關係
    User ..> UserRole
    Activity ..> ActivityStatus
    Registration ..> RegistrationStatus
