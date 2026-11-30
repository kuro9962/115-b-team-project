### UML 類別圖（Class Diagram）

```mermaid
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
```

#### 類別設計重點說明

* **`User`（使用者）**：整合學生（`STUDENT`）與主辦方／管理員（`ORGANIZER`），透過 `role` 區分權限，支援註冊、登入與身份驗證。
* **`Activity`（活動）**：包含活動基本資訊、報名起訖時間、`maxQuota`（名額上限）與 `remainingQuota`（剩餘名額）。內建 `isWithinDeadline()`、`hasAvailableQuota()`、`deductQuota()` 與 `releaseQuota()` 方法，對應名額檢核與釋出邏輯。
* **`Registration`（報名紀錄）**：連結 `User` 與 `Activity`，透過複合唯一鍵（`userId` + `activityId`）從資料庫層級防止重複報名（FR-03），並提供 `isOwnedBy()` 確保學生僅能查看與取消自己的報名（NFR-01）。
* **列舉型別（Enumeration）**：將角色（`UserRole`）、活動狀態（`ActivityStatus`）與報名狀態（`RegistrationStatus`）獨立封裝，避免狀態字串散落各處。
