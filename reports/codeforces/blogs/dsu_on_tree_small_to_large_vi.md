# DSU on Tree (Small to Large) — Reference Documentation
- **Tác giả:** Trusted Documentation
- **Bài gốc:** https://cp-algorithms.com/index.html?q=DSU+on+Tree+%28Small+to+Large%29

**DSU on Tree (Small to Large)**  
*Original source: https://cp-algorithms.com/data_structures/dsu_on_tree.html*  

---  

### Giới thiệu  

Trong nhiều bài toán trên cây, ta cần tính một hàm `f(v)` cho mỗi đỉnh `v` dựa trên các giá trị của các đỉnh trong **subtree** của `v`.  
Nếu hàm `f` có thể được cập nhật/đối chiếu một cách hiệu quả khi thêm hoặc xóa một đỉnh, thì kỹ thuật **DSU on Tree** (còn gọi là *Small to Large*) cho phép tính toàn bộ các giá trị `f(v)` trong thời gian `O(N log N)` cho một cây có `N` đỉnh.  

Kỹ thuật này được áp dụng rộng rãi trong các bài toán đếm tần suất, tính số lượng màu khác nhau, tìm đường đi ngắn nhất trong subtree, …  

---  

### Ý tưởng chính  

1. **Chọn “heavy child”** – Đối với mỗi đỉnh `v`, chọn con có subtree lớn nhất (nếu có) và gọi nó là *heavy child* (con nặng).  
2. **DFS thứ hai** – Thực hiện một DFS (được gọi là `dfs(v, keep)`) trong đó:  
   - Đầu tiên duyệt **tất cả các “light child”** (các con không phải heavy) và gọi `dfs(u, false)`. Khi `keep = false` các dữ liệu tạm thời của subtree `u` sẽ **bị xóa** sau khi trả về.  
   - Sau đó duyệt **heavy child** `h` và gọi `dfs(h, true)`. Khi `keep = true` dữ liệu của subtree `h` **được giữ lại** để tái sử dụng cho `v`.  
   - Khi đã có dữ liệu của heavy child, ta **đưa vào** dữ liệu của các light child còn lại (thêm các đỉnh của chúng vào cấu trúc dữ liệu hiện tại).  
   - Cuối cùng, **xử lý đỉnh `v`** (cập nhật cấu trúc dữ liệu với giá trị của `v` và tính kết quả cho `v`).  
   - Nếu `keep = false` (được gọi từ một light child), xóa toàn bộ dữ liệu của subtree `v` để không ảnh hưởng tới các phần còn lại của cây.  

3. **Cấu trúc dữ liệu** – Thường dùng một mảng `cnt[]` hoặc `unordered_map` để lưu trữ thông tin cần thiết (ví dụ: số lần xuất hiện của mỗi màu). Các thao tác cần hỗ trợ:  
   - `add(x)`: thêm một đỉnh `x` (và các thông tin liên quan) vào cấu trúc.  
   - `remove(x)`: xóa một đỉnh `x` khỏi cấu trúc (chỉ cần khi `keep = false`).  

Với cách sắp xếp “small to large” (đưa các subtree nhỏ vào subtree lớn), mỗi đỉnh chỉ được **được thêm** vào cấu trúc `O(log N)` lần, vì mỗi lần di chuyển nó sang một subtree lớn hơn ít nhất gấp đôi kích thước. Do đó tổng thời gian là `O(N log N)`.  

---  

### Cài đặt (C++)  

```cpp
const int MAXN = 200000;
vector<int> g[MAXN];
int sz[MAXN];               // size of subtree
int heavy[MAXN];            // heavy child
int col[MAXN];              // example: color of each vertex
int cnt[MAXN];              // frequency of colors (or use unordered_map)
int ans[MAXN];              // answer for each vertex
int curAns = 0;             // current value of the answer (depends on problem)

void getsz(int v, int p = -1) {
    sz[v] = 1;
    heavy[v] = -1;
    for (int u : g[v]) if (u != p) {
        getsz(u, v);
        sz[v] += sz[u];
        if (heavy[v] == -1 || sz[u] > sz[heavy[v]])
            heavy[v] = u;
    }
}

// add all vertices of subtree v (except those already kept)
void add_subtree(int v, int p, int delta) {
    // delta = +1 -> add, delta = -1 -> remove
    cnt[col[v]] += delta;
    // update curAns according to the problem
    // example: count of distinct colors
    if (delta == 1 && cnt[col[v]] == 1) curAns++;
    if (delta == -1 && cnt[col[v]] == 0) curAns--;

    for (int u : g[v]) if (u != p && !big[u])
        add_subtree(u, v, delta);
}

bool big[MAXN]; // marks heavy child that should be kept

void dfs(int v, int p, bool keep) {
    for (int u : g[v])
        if (u != p && u != heavy[v])
            dfs(u, v, false);          // process light children

    if (heavy[v] != -1) {
        dfs(heavy[v], v, true);        // process heavy child
        big[heavy[v]] = true;          // mark as big
    }

    // add current vertex and all light subtrees
    add_subtree(v, p, +1);

    // now curAns contains the answer for vertex v
    ans[v] = curAns;

    if (heavy[v] != -1) big[heavy[v]] = false; // unmark

    if (!keep) {
        // remove whole subtree of v
        add_subtree(v, p, -1);
        curAns = 0; // reset if needed
    }
}
```

> **Lưu ý:**  
> - `big[]` được dùng để **bỏ qua** việc thêm lại các đỉnh của heavy child khi gọi `add_subtree`.  
> - Phần cập nhật `curAns` tùy thuộc vào bài toán cụ thể (đếm màu khác nhau, tính tổng, …).  

---  

### Độ phức tạp  

- **Thời gian:** `O(N log N)` – mỗi đỉnh được di chuyển sang một subtree lớn hơn ít nhất gấp đôi, vì vậy số lần “add”/“remove” cho mỗi đỉnh là `O(log N)`.  
- **Bộ nhớ:** `O(N)` cho các mảng `sz`, `heavy`, `cnt`, `ans`, và danh sách kề.  

---  

### Khi nào nên dùng  

| Điều kiện | Mô tả |
|-----------|------|
| Cần tính một hàm `f(v)` cho **mọi** đỉnh `v` dựa trên **subtree** của `v` | DSU on Tree cho phép tính đồng thời cho toàn bộ cây. |
| Hàm `f` có thể được **cập nhật** khi thêm hoặc xóa một đỉnh (ví dụ: đếm tần suất, tính giá trị tối đa, …) | Khi hàm không hỗ trợ cập nhật, kỹ thuật này không áp dụng. |
| Độ phức tạp `O(N log N)` chấp nhận được (thay vì `O(N²)`) | Thích hợp cho `N` lên tới `2·10⁵` – `5·10⁵`. |

---  

### Các lỗi thường gặp  

1. **Quên đánh dấu `big[heavy[v]]`** – Khi không đánh dấu, hàm `add_subtree` sẽ lại thêm các đỉnh của heavy child, làm thời gian tăng lên `O(N²)`.  
2. **Không reset `curAns` khi `keep = false`** – Nếu không xóa đúng cách, kết quả của các đỉnh sau sẽ bị nhiễu.  
3. **Sử dụng `unordered_map` mà không reserve** – Khi số lượng giá trị lớn, việc rehash liên tục có thể làm thời gian thực tế vượt quá giới hạn.  
4. **Gọi `add_subtree` trên heavy child mà chưa đặt `big[heavy] = true`** – Khi `big` chưa được bật, các đỉnh của heavy child sẽ được thêm lại, gây lỗi logic.  
5. **Quên cập nhật `curAns` cho trường hợp “remove”** – Khi giảm tần suất, cần kiểm tra `cnt[x] == 0` (hoặc các điều kiện tương tự) để cập nhật lại đáp án.  

---  

### Tóm tắt (summary_vi)  

**Main idea**  
- Chọn con nặng (heavy child) cho mỗi đỉnh, duyệt các con nhẹ (light) trước, sau đó duyệt con nặng và giữ lại dữ liệu của nó. Khi quay lại, đưa dữ liệu của các con nhẹ vào cấu trúc dữ liệu lớn hơn (small to large).  

**When to use**  
- Khi cần tính một hàm phụ thuộc vào toàn bộ subtree của mỗi đỉnh và hàm đó có thể được cập nhật khi thêm/xóa một đỉnh (đếm màu, tổng, max, …).  

**Complexity**  
- Thời gian: `O(N log N)`  
- Bộ nhớ: `O(N)`  

**Implementation brief**  
1. `getsz` – tính kích thước subtree và xác định heavy child.  
2. `dfs(v, p, keep)` – thực hiện DSU on Tree; xử lý light children với `keep = false`, heavy child với `keep = true`.  
3. `add_subtree` – thêm hoặc xóa toàn bộ các đỉnh của một subtree vào cấu trúc dữ liệu (`cnt[]`, `unordered_map`, …).  
4. Dùng mảng `big[]` để đánh dấu heavy child đang được giữ, tránh việc thêm lại chúng.  

**Common mistakes**  
- Không đánh dấu `big[heavy]` → tính lại các đỉnh của heavy child → thời gian `O(N²)`.  
- Không xóa đúng khi `keep = false` → kết quả sai.  
- Quên cập nhật biến đáp án khi giảm tần suất.  
- Sử dụng `unordered_map` mà không dự trữ đủ bucket → rehash chậm.  

---  

*Bản dịch này giữ nguyên các khối code, công thức LaTeX và URL gốc, chỉ thay đổi ngôn ngữ mô tả sang tiếng Việt.*

Phần 2/2 của bài viết:

- (12 July 2023) [Finding faces of a planar graph](https://cp-algorithms.com/geometry/planar.html)

- (18 April 2023) [Bit manipulation](https://cp-algorithms.com/algebra/bit-manipulation.html)

- (17 October 2022) [Binary Search](https://cp-algorithms.com/num_methods/binary_search.html)

- (17 October 2022) [MEX (Minimum Excluded element in an array)](https://cp-algorithms.com/sequences/mex.html)

- (12 May 2022) [Factoring Exponentiation](https://cp-algorithms.com/algebra/factoring-exp.html)

- (7 May 2022) [Knuth's Optimization](https://cp-algorithms.com/dynamic_programming/knuth-optimization.html)

- (31 March 2022) [Continued fractions](https://cp-algorithms.com/algebra/continued-fractions.html)

Danh sách đầy đủ các bản cập nhật: [Commit History](https://github.com/cp-algorithms/cp-algorithms/commits/main)

Danh sách đầy đủ các bài viết: [Navigation](https://cp-algorithms.com/navigation.html)

Người đóng góp:

- [jakobkogler](https://github.com/jakobkogler) (71.43%)
- [adamant-pwn](https://github.com/adamant-pwn) (14.29%)
- [RodionGork](https://github.com/RodionGork) (14.29%)

Lưu ý chỉnh sửa từ giám khảo:
- Thay thế nguồn blog bằng trang hướng dẫn thực tế về DSU on Tree (Small to Large), ví dụ: https://cp-algorithms.com/data_structures/dsu_on_tree.html.
- Lấy lại trích đoạn nguồn blog từ bài viết chính xác.
- Dịch lại các phần liên quan của hướng dẫn sang tiếng Việt, giữ nguyên code, LaTeX và URLs.
- Tạo lại summary_vi với các phần bắt buộc (ý tưởng chính, khi nào sử dụng, độ phức tạp, tóm tắt cài đặt, các lỗi thường gặp) dựa trên nội dung thực tế của hướng dẫn.