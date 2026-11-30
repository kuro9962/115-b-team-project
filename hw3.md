### 1. 功能性需求（Functional Requirements）

| 編號 | 功能性需求 |
| :---: | :--- |
| **FR-01** | 學生可以查詢活動清單與活動詳細資料。 |
| **FR-02** | 學生可以在報名期限內，報名尚有名額的活動。 |
| **FR-03** | 系統應阻止同一學生重複報名同一活動。 |
| **FR-04** | 學生可以在報名截止前取消自己的報名，系統隨即釋出名額。 |
| **FR-05** | 活動管理員可以建立活動，設定活動內容、報名期限及名額。 |
| **FR-06** | 活動管理員可以查看自己管理活動的報名名單。 |

---

### 2. 非功能性需求（Non-Functional Requirements）

| 編號 | 類別 | 非功能性需求 |
| :---: | :---: | :--- |
| **NFR-01** | 安全性 | 每次存取報名資料時均須檢查權限，學生只能查看及取消自己的報名。 |
| **NFR-02** | 效能 | 在 100 筆活動資料、20 位同時使用者的測試條件下，95% 的活動清單查詢應於 3 秒內完成。 |
| **NFR-03** | 易用性 | 學生從活動詳細頁開始，最多三個操作步驟即可完成報名。 |

### 系統使用案例圖（Use Case Diagram）

```mermaid
flowchart LR
    %% 定義樣式
    classDef actor fill:#fff3e0,stroke:#ef6c00,stroke-width:2px,color:#000,font-weight:bold
    classDef usecase fill:#e8f5e9,stroke:#2e7d32,stroke-width:1.5px,color:#000
    classDef subcase fill:#f1f8e9,stroke:#558b2f,stroke-width:1px,stroke-dasharray: 5 5,color:#000

    %% 參與者 (Actors)
    Student(["👤 學生<br/><<Actor>>"]):::actor
    Admin(["👤 活動管理員<br/><<Actor>>"]):::actor

    %% 系統邊界 (System Boundary)
    subgraph System ["系學會活動報名與名額管理系統"]
        direction TB
        UC1(["UC-01: 查詢活動清單與詳情"]):::usecase
        UC2(["UC-02: 報名活動"]):::usecase
        UC3(["UC-03: 取消報名"]):::usecase
        UC4(["UC-04: 建立與設定活動"]):::usecase
        UC5(["UC-05: 查看活動報名名單"]):::usecase
        
        %% 系統內部包含之共用驗證/檢核邏輯
        UC_Auth(["驗證使用者身份與權限"]):::subcase
        UC_Check(["檢查報名期限、名額與重複性"]):::subcase
    end

    %% 學生關聯
    Student --- UC1
    Student --- UC2
    Student --- UC3

    %% 管理員關聯
    Admin --- UC4
    Admin --- UC5

    %% Include 包含關係 (虛線箭頭)
    UC2 -.->|"<<include>>"| UC_Check
    UC2 -.->|"<<include>>"| UC_Auth
    UC3 -.->|"<<include>>"| UC_Auth
    UC4 -.->|"<<include>>"| UC_Auth
    UC5 -.->|"<<include>>"| UC_Auth
