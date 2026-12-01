# Codeforces Progress & Algorithm Suggestions — `Raiden_Shougun` (2026-11-30)

## Tổng quan tiến độ
- **Handle:** [Raiden_Shougun](https://codeforces.com/profile/Raiden_Shougun)
- **Rating hiện tại:** 1764 (band: `expert`)
- **Cửa sổ độ khó:** 2000 – 2264
- **Số lần nộp bài (48.0h qua):** 0
- **Số bài AC:** 0
- **Tỷ lệ WA:** 0.0%
- **Rating bài AC trung bình:** N/A
- **Thay đổi rating:** +0

## Tag ưu tiên cần cải thiện
- **`dfs and similar`** (tag có tỷ lệ sai cao): attempts=21, wrong=16, wa_rate=76.2%
- **`trees`** (tag có tỷ lệ sai cao): attempts=21, wrong=16, wa_rate=76.2%
- **`brute force`** (tag có tỷ lệ sai cao): attempts=42, wrong=29, wa_rate=69.0%
- **`dp`** (tag có tỷ lệ sai cao): attempts=33, wrong=22, wa_rate=66.7%
- **`dsu`** (tag có tỷ lệ sai cao): attempts=6, wrong=4, wa_rate=66.7%
- **`hashing`** (tag có tỷ lệ sai cao): attempts=3, wrong=2, wa_rate=66.7%
- **`matrices`** (tag có tỷ lệ sai cao): attempts=3, wrong=2, wa_rate=66.7%
- **`shortest paths`** (tag có tỷ lệ sai cao): attempts=3, wrong=2, wa_rate=66.7%

## Đề xuất thuật toán mới
### 1. Strongly Connected Components
> Điểm giám khảo: **4.80 / 5.00** (`accept`)

#### Vì sao hợp với bạn
Thuật toán Strongly Connected Components phù hợp với bạn vì nó nằm trong khoảng mức độ từ 2000 đến 2600, đòi hỏi kỹ năng xử lý đồ thị và DFS. Quy tắc ưu tiên "high_wa_rate" đã được kích hoạt do tag "dfs and similar" có tỷ lệ sai cao, cụ thể là 0.7619 sau 21 lần thử với 16 lần sai. Việc tập trung vào các bài toán thuộc tag này sẽ giúp bạn khắc phục điểm yếu và giảm thiểu lỗi trong các bài thi tương lai.

#### Bài luyện tập chưa làm
- [2245D2 — Construct an Array (Hard Version)](https://codeforces.com/problemset/problem/2245/D2) (Rating: **2000**, Tags: `2-sat, constructive algorithms, dfs and similar, graphs, implementation`)
- [2253E — Diameter Intersections](https://codeforces.com/problemset/problem/2253/E) (Rating: **2200**, Tags: `brute force, dfs and similar, fft, graphs, implementation, trees`)
- [2259H — Treasure Map Destruction (Counting Version)](https://codeforces.com/problemset/problem/2259/H) (Rating: **2200**, Tags: `dfs and similar, dp, dsu, graphs, math`)

#### Blog thuật toán gốc (Trung Quốc)
- **Tiêu đề:** D14【模板】强连通分量 Tarjan 算法 - 董晓 - 博客园
- **Nguồn:** www.cnblogs.com
- **Link:** https://www.cnblogs.com/dx123/p/16320476.html

#### Tóm tắt tiếng Việt
**Ý tưởng chính**  
Tarjan algorithm dùng DFS để đồng thời tính thời gian khám phá `dfn[u]` và giá trị `low[u]` (điểm thấp nhất mà `u` hoặc các con của nó có thể tới). Khi duyệt một đỉnh `u`, các đỉnh chưa được thăm được đệ quy, sau khi quay lại `low[u]` được cập nhật bằng `low[v]`. Nếu một đỉnh `v` đã thăm nhưng chưa thuộc thành phần mạnh nào (vẫn trong ngăn xếp), `low[u]` được cập nhật bằng `dfn[v]`. Khi `low[u] == dfn[u]` thì `u` là gốc của một SCC; các đỉnh được pop ra ngăn xếp cho tới `u` tạo thành một SCC.

**Khi nào dùng**  
Bài viết gốc không đề cập.

**Độ phức tạp**  
\(O(n+m)\) – duyệt mỗi đỉnh và mỗi cạnh đúng một lần.

**Cách cài đặt (tóm tắt)**  

1. Khởi tạo mảng `dfn`, `low`, `scc` (số SCC), `stk` (ngăn xếp), `tim` và `cnt`.  
2. Hàm `tarjan(u)`  
   - `dfn[u] = low[u] = ++tim; push u vào stk`.  
   - Duyệt mọi `v` trong `e[u]`  
     * Nếu `dfn[v]==0` → `tarjan(v)`, `low[u]=min(low[u], low[v])`.  
     * Ngược lại, nếu `scc[v]==0` (v chưa thuộc SCC) → `low[u]=min(low[u], dfn[v])`.  
   - Sau vòng lặp, nếu `low[u]==dfn[u]` → tạo SCC mới: pop các đỉnh từ stk tới `u`, gán `scc[v]=cnt`, tăng `siz[cnt]`.  
3. Trong `main` đọc `n,m`, xây dựng danh sách kề `e`.  
4. Gọi `tarjan(i)` cho mọi đỉnh chưa thăm.  
5. Đếm số SCC có kích thước > 1 (hoặc xử lý tùy bài toán) và in kết quả.

**Lỗi thường gặp**  
Bài viết gốc không đề cập.

#### Bản dịch tiếng Việt đầy đủ
- [Đọc bản dịch đầy đủ](blogs/strongly_connected_components_vi.md)
