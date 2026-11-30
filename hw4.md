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

#### UC03 報名活動 — 循序圖

```mermaid
sequenceDiagram
    autonumber
    actor User as 一般使用者 (User)
    participant UI as 前端介面 (ActivityDetailPage)
    participant Ctrl as 報名控制器 (RegistrationController)
    participant Act as 活動物件 (Activity)
    participant Reg as 報名紀錄 (Registration)

    User->>UI: 1. 點擊「立即報名」
    UI-->>User: 2. 顯示報名確認視窗
    User->>UI: 3. 點擊「確認報名」
    UI->>Ctrl: submitRegistration(userId, activityId)
    activate Ctrl

    Ctrl->>Act: isWithinDeadline() & hasAvailableQuota()
    activate Act
    Act-->>Ctrl: 回傳期限與名額檢核結果
    deactivate Act

    alt 超過報名期限 或 名額已滿 (UC06 失敗)
        Ctrl-->>UI: 4a. 回傳錯誤（名額已滿或已截止）
        UI-->>User: 顯示報名失敗提示訊息
    else 條件符合，進一步檢查重複報名
        Ctrl->>Reg: checkDuplicate(userId, activityId)
        activate Reg
        Reg-->>Ctrl: 回傳是否已存在有效報名
        deactivate Reg

        alt 已重複報名
            Ctrl-->>UI: 4b. 回傳錯誤（請勿重複報名）
            UI-->>User: 顯示重複報名提示訊息
        else 檢核全數通過
            Ctrl->>Act: deductQuota()
            activate Act
            Act-->>Ctrl: 剩餘名額減 1 完成
            deactivate Act

            Ctrl->>Reg: createRegistration(userId, activityId)
            activate Reg
            Reg-->>Ctrl: 建立 CONFIRMED 報名紀錄
            deactivate Reg

            Ctrl-->>UI: 5. 回傳報名成功狀態
            UI-->>User: 顯示「報名成功」並更新剩餘名額
        end
    end
    deactivate Ctrl
```
#### UC03 報名活動 — 活動圖

```mermaid
flowchart TD
    Start((●)) --> Step1["進入活動詳細頁面 (UC02)"]
    Step1 --> Step2["點擊「立即報名」並確認送出"]
    Step2 --> CheckDeadline{"是否在報名期限內？<br/>(UC06)"}

    CheckDeadline -- 否 --> ErrDeadline["提示「已超過報名截止時間」"]
    CheckDeadline -- 是 --> CheckQuota{"活動是否尚有剩餘名額？<br/>(UC06)"}

    CheckQuota -- 否 --> ErrQuota["提示「本活動名額已額滿」"]
    CheckQuota -- 是 --> CheckDup{"是否已重複報名此活動？"}

    CheckDup -- 是 --> ErrDup["提示「您已報名過此活動」"]
    CheckDup -- 否 --> Deduct["扣減活動剩餘名額 (-1)"]

    Deduct --> SaveReg["寫入有效報名紀錄 (CONFIRMED)"]
    SaveReg --> Success["顯示「報名成功」並更新個人紀錄"]

    ErrDeadline --> End(((◉)))
    ErrQuota --> End
    ErrDup --> End
    Success --> End
```

#### UC04 取消報名 — 循序圖

```mermaid
sequenceDiagram
    autonumber
    actor User as 一般使用者 (User)
    participant UI as 前端介面 (MyRegistrationsPage)
    participant Ctrl as 報名控制器 (RegistrationController)
    participant Reg as 報名紀錄 (Registration)
    participant Act as 活動物件 (Activity)

    User->>UI: 1. 點擊「取消報名」
    UI-->>User: 2. 跳出二次確認視窗
    User->>UI: 3. 點擊「確定取消」
    UI->>Ctrl: cancelRegistration(userId, registrationId)
    activate Ctrl

    Ctrl->>Reg: isOwnedBy(userId)
    activate Reg
    Reg-->>Ctrl: 回傳權限驗證結果
    deactivate Reg

    alt 非本人報名紀錄 (NFR-01 權限不符)
        Ctrl-->>UI: 4a. 回傳 403 無權限錯誤
        UI-->>User: 顯示「無權限取消他人報名」
    else 權限驗證通過
        Ctrl->>Act: isWithinDeadline()
        activate Act
        Act-->>Ctrl: 回傳是否超過報名截止時間
        deactivate Act

        alt 已超過報名截止時間
            Ctrl-->>UI: 4b. 回傳錯誤（已逾截止期限）
            UI-->>User: 顯示「已超過報名截止時間，無法取消」
        else 尚未截止，執行取消與名額釋出
            Ctrl->>Reg: cancel(userId)
            activate Reg
            Reg-->>Ctrl: 狀態更新為 CANCELLED
            deactivate Reg

            Ctrl->>Act: releaseQuota()
            activate Act
            Act-->>Ctrl: 剩餘名額加 1 完成 (UC07)
            deactivate Act

            Ctrl-->>UI: 5. 回傳取消成功狀態
            UI-->>User: 顯示「已成功取消報名」通知
        end
    end
    deactivate Ctrl
```

#### UC04 取消報名 — 活動圖

```mermaid
flowchart TD
    Start((●)) --> Step1["進入個人報名紀錄頁面 (UC05)"]
    Step1 --> Step2["選擇目標活動並點擊「取消報名」"]
    Step2 --> Step3["於確認視窗點擊「確定取消」"]
    Step3 --> CheckAuth{"驗證是否為報名者本人？<br/>(NFR-01)"}

    CheckAuth -- 否 --> ErrAuth["拒絕存取並提示「無權限操作」"]
    CheckAuth -- 是 --> CheckDeadline{"目前是否尚未超過報名截止時間？"}

    CheckDeadline -- 否 --> ErrDeadline["提示「已超過截止期限，無法取消」"]
    CheckDeadline -- 是 --> UpdateReg["更新報名紀錄狀態為 CANCELLED"]

    UpdateReg --> ReleaseQuota["釋出活動剩餘名額 (+1)<br/>(UC07)"]
    ReleaseQuota --> Success["顯示「已成功取消報名」通知"]

    ErrAuth --> End(((◉)))
    ErrDeadline --> End
    Success --> End
```

#### UC08 建立活動 — 循序圖

```mermaid
sequenceDiagram
    autonumber
    actor Admin as 主辦方 / 管理員 (Organizer)
    participant UI as 管理後台介面 (AdminDashboard)
    participant Ctrl as 活動控制器 (ActivityController)
    participant UserObj as 使用者物件 (User)
    participant Act as 活動物件 (Activity)

    Admin->>UI: 1. 點擊「建立新活動」
    UI-->>Admin: 2. 顯示活動建立表單
    Admin->>UI: 3. 填寫活動資訊、期限與名額並點擊「確認發布」
    UI->>Ctrl: createActivity(userId, activityDTO)
    activate Ctrl

    Ctrl->>UserObj: isOrganizer()
    activate UserObj
    UserObj-->>Ctrl: 回傳管理員權限確認
    deactivate UserObj

    Ctrl->>Ctrl: validateForm(title, deadlines, maxQuota)

    alt 欄位格式或時間邏輯錯誤
        Ctrl-->>UI: 4a. 回傳欄位驗證錯誤訊息
        UI-->>Admin: 標示錯誤欄位並提示修正
    else 驗證通過
        Ctrl->>Act: new Activity(activityDTO)
        activate Act
        Act-->>Ctrl: 儲存新活動並設狀態為 OPEN
        deactivate Act

        Ctrl-->>UI: 5. 回傳建立成功與新活動 ID
        UI-->>Admin: 顯示「活動發布成功」並上架至列表
    end
    deactivate Ctrl
```

#### UC08 建立活動 — 活動圖

```mermaid
flowchart TD
    Start((●)) --> Step1["登入管理後台並點擊「建立新活動」"]
    Step1 --> Step2["填寫活動名稱、內容、舉辦與報名截止時間、名額上限"]
    Step2 --> Step3["點擊「確認發布」"]
    Step3 --> Validate{"驗證欄位完整性與邏輯？<br/>(名額 > 0 且 截止時間 < 活動時間)"}

    Validate -- 驗證失敗 --> ShowErr["標示錯誤欄位並提示修正"]
    ShowErr --> Step2

    Validate -- 驗證通過 --> CreateAct["建立活動資料並初始化剩餘名額 = 名額上限"]
    CreateAct --> Publish["設定活動狀態為 OPEN 並上架至活動列表 (UC02)"]
    Publish --> Success["顯示「活動建立成功」"]
    Success --> End(((◉)))
```
