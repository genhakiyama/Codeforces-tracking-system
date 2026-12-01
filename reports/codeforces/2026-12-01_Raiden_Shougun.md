# Báo cáo tiến độ & Đề xuất thuật toán Codeforces — `Raiden_Shougun` (2026-12-01)

## Tổng quan tiến độ
- **Tài khoản:** [Raiden_Shougun](https://codeforces.com/profile/Raiden_Shougun)
- **Rating hiện tại:** 1764 (nhóm trình độ: `expert`)
- **Cửa sổ độ khó:** 2000 – 2264
- **Số lần nộp bài (48.0h qua):** 0
- **Số bài AC:** 0
- **Tỷ lệ WA:** 0.0%
- **Rating bài AC trung bình:** Chưa có
- **Thay đổi rating:** +0

## Tag ưu tiên cần cải thiện
- **`dfs and similar`** (tag có tỷ lệ sai cao): số lần thử=21, sai=16, tỷ lệ WA=76.2%
- **`trees`** (tag có tỷ lệ sai cao): số lần thử=21, sai=16, tỷ lệ WA=76.2%
- **`brute force`** (tag có tỷ lệ sai cao): số lần thử=42, sai=29, tỷ lệ WA=69.0%
- **`dp`** (tag có tỷ lệ sai cao): số lần thử=33, sai=22, tỷ lệ WA=66.7%
- **`dsu`** (tag có tỷ lệ sai cao): số lần thử=6, sai=4, tỷ lệ WA=66.7%
- **`hashing`** (tag có tỷ lệ sai cao): số lần thử=3, sai=2, tỷ lệ WA=66.7%
- **`matrices`** (tag có tỷ lệ sai cao): số lần thử=3, sai=2, tỷ lệ WA=66.7%
- **`shortest paths`** (tag có tỷ lệ sai cao): số lần thử=3, sai=2, tỷ lệ WA=66.7%

## Đề xuất thuật toán mới
### 1. Leftist Tree (Mergeable Heap) — `左偏树 (可并堆)`
> Điểm giám khảo: **4.40 / 5.00** (Chấp nhận)

#### Nguồn gốc & Tài liệu tham khảo
- **Bài báo / Tài liệu gốc:** 左偏树的特点及其应用
- **Tác giả:** 黄源河 (Huang Yuanhe) (2005)
- **Nguồn / Hội nghị:** IOI 2005 中国国家集训队论文
- **Liên kết tham khảo:** https://oi-wiki.org/ds/leftist-tree/

#### Vì sao hợp với bạn
Thuật toán Leftist Tree phù hợp vì bạn đang gặp tỷ lệ sai (WA) cao 76,19% trên thẻ "trees" (16/21 lần nộp sai) – chính quy tắc `high_wa_rate` đã kích hoạt. Cây lệch trái là đống có thể hợp nhất (mergeable heap) đảm bảo độ phức tạp O(log n) cho mọi thao tác hợp nhất, chèn, xóa, rất hữu ích cho các bài toán đòi hỏi gộp đống trên cây hoặc dãy (ví dụ SCOI2011, BOI2004). Tài liệu tham khảo "左偏树的特点及其应用" của Hoàng Nguyên Hà (2005), bài báo đội tuyển IOI 2005 Trung Quốc, cung cấp cơ sở lý thuyết chặt chẽ và giá trị thực chiến cao cho các đối thủ rating 2100–2800.

#### Bài luyện tập chưa làm
- [2183D2 — Tree Coloring (Hard Version)](https://codeforces.com/problemset/problem/2183/D2) (Độ khó: **2100**, Thẻ: `combinatorics, constructive algorithms, data structures, dfs and similar, greedy, implementation, trees`)
- [2229E — Deconstruction Tree](https://codeforces.com/problemset/problem/2229/E) (Độ khó: **2100**, Thẻ: `combinatorics, data structures, dp, graphs, trees`)
- [2254G — Nightcrawler](https://codeforces.com/problemset/problem/2254/G) (Độ khó: **2200**, Thẻ: `data structures, dfs and similar, dp, greedy, sortings, trees`)

#### Blog thuật toán gốc (Trung Quốc)
- **Tiêu đề:** 左偏树 - OI Wiki
- **Nguồn:** oi-wiki.org
- **Liên kết:** https://oi-wiki.org/ds/leftist-tree

#### Tóm tắt tiếng Việt
**Ý tưởng chính**  
Leftist Tree (cây lệch trái) là cây nhị phân vừa giữ tính chất đống (giá trị gốc nhỏ nhất) vừa giữ tính chất "lệch trái": `dist` (khoảng cách đến nút ngoài gần nhất) của con trái luôn ≥ `dist` của con phải. Nhờ đó đường đi bên phải tối đa O(log n), cho phép hợp nhất hai đống trong O(log n).

**Khi nào dùng**  
Cần cấu trúc dữ liệu hỗ trợ hợp nhất đống (merge), chèn, xóa gốc, xóa nút bất kỳ, cộng/trừ/nhân lazy tag cho toàn bộ đống – thường gặp trong bài toán trên cây, dãy số, hoặc khi phải gộp nhiều hàng đợi ưu tiên.

**Độ phức tạp**  
- `merge`, `insert`, `delete_root`, `delete_arbitrary`: O(log n) worst-case.  
- Lazy tag (add, multiply positive): O(1) mỗi nút, push down khi cần.

**Cách cài đặt (tóm tắt)**  
```cpp
struct Node { int val, d, ls, rs; };
int merge(int x, int y) {
    if (!x || !y) return x | y;
    if (t[x].val > t[y].val) swap(x, y);
    t[x].rs = merge(t[x].rs, y);
    if (t[t[x].rs].d > t[t[x].ls].d) swap(t[x].ls, t[x].rs);
    t[x].d = t[t[x].rs].d + 1;
    return x;
}
```
- Chèn: `merge(root, new_node)`.  
- Xóa gốc: `merge(t[root].ls, t[root].rs)`.  
- Xóa nút bất kỳ: cần con trỏ cha hoặc đánh dấu xóa lười, sau đó `merge` hai con.  
- Lazy tag: lưu `add`, `mul` trên nút, `push_down` khi truy cập con.

**Lỗi thường gặp**  
- Quên cập nhật `dist` sau `merge`.  
- Nhầm định nghĩa `dist` của nút rỗng: code dùng `-1`, văn bản dùng `0` → dễ sai so sánh.  
- Hoán đổi con trái/phái sai điều kiện (`dist` trái < `dist` phải).  
- Không `push_down` lazy tag trước khi đệ quy `merge` hoặc truy cập con.  
- Đệ quy sâu gây tràn stack (dù log n, nhưng C++ có thể cần tăng stack size).

#### Bản dịch tiếng Việt đầy đủ
- [Đọc bản dịch đầy đủ](blogs/leftist_tree_mergeable_heap_vi.md)
