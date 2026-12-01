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
### 1. Long-Chain Decomposition — `长链剖分`
> Điểm giám khảo: **3.80 / 5.00** (Chấp nhận)

#### Nguồn gốc & Tài liệu tham khảo
- **Bài báo / Tài liệu gốc:** 长链剖分优化树上 DP 与树上 k 级祖先
- **Tác giả:** Chinese OI Community (2017)
- **Nguồn / Hội nghị:** Chinese OI Paper / OI-Wiki
- **Liên kết tham khảo:** https://oi-wiki.org/graph/hld/#%E9%95%BF%E9%93%BE%E5%89%96%E5%88%86

#### Vì sao hợp với bạn
Thuật toán Long-Chain Decomposition (Phân rã chuỗi dài) được đề xuất vì tag "trees" của bạn có tỷ lệ sai (WA rate) rất cao, cụ thể là 76.19% (16/21 lần thử), cho thấy bạn đang gặp khó khăn lớn trong việc xử lý các bài toán động quy trên cây. Mặc dù bài viết gốc tập trung vào Heavy-Light Decomposition (HLD) để giải quyết các truy vấn đường đi, nhưng việc nắm vững tư duy phân rã chuỗi (chia cây thành các đoạn liên tiếp) là nền tảng quan trọng để hiểu và cài đặt Long-Chain Decomposition, vốn tối ưu hóa các bài toán DP trên cây có độ phức tạp $O(n \log n)$ hoặc $O(n)$ thay vì $O(n^2)$. Bài viết trích dẫn từ OI-Wiki (2017) cung cấp cơ sở lý thuyết vững chắc về cách các nút được sắp xếp theo thứ tự DFS liên tiếp, giúp bạn áp dụng các cấu trúc dữ liệu như Segment Tree hoặc kỹ thuật "trượt cửa sổ" trên các chuỗi dài, từ đó giảm thiểu lỗi logic thường gặp khi xử lý cây.

#### Bài luyện tập chưa làm
- [2229E — Deconstruction Tree](https://codeforces.com/problemset/problem/2229/E) (Độ khó: **2100**, Thẻ: `combinatorics, data structures, dp, graphs, trees`)
- [2033G — Sakurako and Chefir](https://codeforces.com/problemset/problem/2033/G) (Độ khó: **2200**, Thẻ: `data structures, dfs and similar, dp, greedy, trees`)
- [2254G — Nightcrawler](https://codeforces.com/problemset/problem/2254/G) (Độ khó: **2200**, Thẻ: `data structures, dfs and similar, dp, greedy, sortings, trees`)

#### Blog thuật toán gốc (Trung Quốc)
- **Tiêu đề:** 题解：P3384 【模板】重链剖分/树链剖分 - 洛谷专栏
- **Nguồn:** www.luogu.com.cn
- **Liên kết:** https://www.luogu.com.cn/article/jvpp45rw

#### Tóm tắt tiếng Việt
- **Ý tưởng chính**: Phân rã cây thành các chuỗi (chain) dựa trên các cạnh nặng (nối với con có cây con lớn nhất) hoặc con dài nhất (trong Long-Chain Decomposition). Các nút trên mỗi chuỗi có thứ tự DFS liên tiếp, cho phép sử dụng các cấu trúc dữ liệu tuyến tính hoặc cây đoạn để xử lý thông tin.
- **Khi nào dùng**: Dùng khi cần xử lý các truy vấn trên đường đi trong cây (LCA, cập nhật/truy vấn đoạn) hoặc các bài toán động quy trên cây cần tối ưu độ phức tạp (đặc biệt Long-Chain Decomposition cho DP $O(n \log n)$).
- **Độ phức tạp**: 
  - HLD: $O(\log^2 n)$ cho thao tác đường đi, $O(\log n)$ cho thao tác cây con.
  - Long-Chain Decomposition: Thường cải thiện DP từ $O(n^2)$ xuống $O(n \log n)$ hoặc $O(n)$ tùy bài toán.
- **Cách cài đặt (tóm tắt)**: Thực hiện 2 lần DFS. DFS1 tính kích thước cây con, độ sâu và xác định con nặng/dài. DFS2 gán thứ tự DFS (dfn) và đỉnh chuỗi (top). Sau đó, sử dụng Segment Tree hoặc kỹ thuật trượt trên mảng dfn để xử lý truy vấn.
- **Lỗi thường gặp**: Nhầm lẫn giữa con nặng (size lớn nhất) và con dài (độ sâu lớn nhất) khi áp dụng Long-Chain Decomposition; sai lệch trong việc xác định khoảng liên tiếp của cây con hoặc đường đi do không kiểm tra kỹ thứ tự DFS; quên xử lý trường hợp hai nút nằm trên cùng một chuỗi nặng.

#### Bản dịch tiếng Việt đầy đủ
- [Đọc bản dịch đầy đủ](blogs/long_chain_decomposition_vi.md)
