# 题解：P3384 【模板】重链剖分/树链剖分 - 洛谷专栏
- **Tác giả / Nguồn:** www.luogu.com.cn
- **Bài gốc:** https://www.luogu.com.cn/article/jvpp45rw

# Tài liệu giải thích: P3384 【Mẫu】Phân rã chuỗi nặng / Phân rã chuỗi cây

## 1. Giới thiệu thuật toán:

Phân rã chuỗi cây (Tree Chain Decomposition) là một thuật toán được sử dụng rất thường xuyên trong các cuộc thi Tin học, nó phân chia cây thành dạng nhiều chuỗi (chain) để duy trì thông tin trên đường đi trong cây. Phân rã chuỗi cây có nhiều dạng, như phân rã chuỗi nặng (Heavy-Light Decomposition), phân rã chuỗi dài (Long Chain Decomposition) và phân rã chuỗi thực (Preferred Path Decomposition) v.v., tài liệu này chỉ đề cập đến phân rã chuỗi nặng.

Phân rã chuỗi nặng có thể chia bất kỳ đường đi nào trên cây thành không quá $O(\log n)$ đoạn chuỗi nặng.

Phân rã chuỗi nặng đảm bảo các nút trên mỗi chuỗi nặng được phân ra đều có thứ tự DFS (dfs order) liên tiếp, do đó có thể sử dụng cây đoạn (Segment Tree) hoặc các cấu trúc dữ liệu duy trì dãy khác để duy trì thông tin trên đường đi cây. Ngoài ra, phân rã chuỗi nặng còn thường được dùng để thực hiện các chức năng khác, như tìm tổ tiên chung gần nhất (LCA) v.v.

### Định nghĩa:

- **Nút con nặng (Heavy child)**: Đối với mỗi nút không phải lá, định nghĩa nút con có **cây con lớn nhất** trong các nút con của nó (nếu bằng nhau thì lấy tùy ý) là nút con nặng.
- **Nút con nhẹ (Light child)**: Đối với mỗi nút không phải lá, định nghĩa **trừ nút con nặng ra** tất cả các nút con còn lại là nút con nhẹ.
- **Cạnh nặng (Heavy edge)**: Đối với mỗi nút không phải lá, định nghĩa cạnh nối nó với **nút con nặng** là cạnh nặng.
- **Cạnh nhẹ (Light edge)**: Đối với mỗi nút không phải lá, định nghĩa cạnh nối nó với **nút con nhẹ** là cạnh nhẹ.
- **Chuỗi nặng (Heavy chain)**: Định nghĩa chuỗi được cấu thành bởi một số **cạnh nặng** nối đầu nối đuôi nhau là chuỗi nặng. Nút đơn lẻ cũng được xem là một chuỗi nặng.

**Như hình minh họa**:

(Hình ảnh nguồn từ **OI Wiki**)

## 2. Triển khai code:

Triển khai phân rã chuỗi cây bao gồm hai lần **DFS**.

DFS thứ nhất ghi lại **nút cha**, **độ sâu**, **kích thước cây con**, **nút con nặng** của mỗi nút. DFS thứ hai ghi lại **đỉnh chuỗi (top)** mà mỗi nút thuộc về, **thứ tự DFS (dfn)** và **mã số nút (id)** tương ứng với thứ tự DFS đó. Dưới đây là code triển khai, chi tiết nằm trong chú thích:

```cpp
int fa[N],top[N],son[N],size[N],deep[N],w[N],dfn[N],cnt_tree;
void dfs1(int x){
    size[x]=1;//Đánh dấu kích thước cây con của mỗi nút, ban đầu là 1, vì bao gồm chính nút đó
    int maxson=-1;//Ghi lại kích thước cây con gốc tại nút con nặng
    for(int i=head[x];i;i=t[i].next){
        int y=t[i].ver;
        if(y==fa[x]) continue;
        deep[y]=deep[x]+1,fa[y]=x,dfs1(y),size[x]+=size[y];//Cập nhật độ sâu, kích thước cây con, nút cha等信息
        if(maxson < size[y]) maxson=size[y],son[x]=y;//Cập nhật nút con nặng
    }
}
void dfs2(int x,int topf){
    dfn[x]=++cnt_tree,w[cnt_tree]=val[x],top[x]=topf;//Gán thứ tự DFS, giá trị, đỉnh chuỗi
    if(son[x]) dfs2(son[x],topf);//Nếu có nút con nặng, tiếp tục mở rộng chuỗi nặng hiện tại
    for(int i=head[x];i;i=t[i].next){
        int y=t[i].ver;
        if(y==fa[x]||y==son[x]) continue;
        dfs2(y,y);//Nút con nhẹ tự thành chuỗi nặng mới, đỉnh chuỗi là chính nó
    }
}
```

## 3. Giải quyết vấn đề

Đã xong phần phân rã chuỗi cây, giờ quay lại bài toán này.
Dễ dàng nhận ra rằng, mã số của mỗi nút trong một chuỗi nặng và trong một cây con đều là liên tiếp. Yêu cầu bài toán là xử lý cập nhật và truy vấn trên đường đi và trên cây con, chúng ta chia làm hai loại vấn đề thảo luận:

**Trên đường đi:**
Tương tự tư duy nhị phân (binary lifting) tìm tổ tiên chung gần nhất, hai nút liên tục nhảy lên trên, nhảy đến nút cha của đỉnh chuỗi nặng mà nó thuộc về, mỗi lần xử lý nút có đỉnh chuỗi sâu hơn, cho đến khi nhảy vào cùng một chuỗi nặng, dọc đường đối với mỗi chuỗi nặng dùng cây đoạn duy trì cập nhật và truy vấn khoảng. Độ phức tạp thời gian $O(\log^2 n)$.

**Trên cây con:**
Do thứ tự DFS của cây con là liên tiếp, cập nhật hoặc truy vấn một cây con của nút chỉ cần xử lý đoạn khoảng thứ tự DFS liên tiếp đó, dùng cây đoạn duy trì即可. Độ phức tạp thời gian $O(\log n)$.

### Chứng minh tính đúng đắn:

Về tại sao làm như vậy là đúng, dưới đây cung cấp chứng minh:
Gọi $x$ và $y$ là hai nút, $z$ là tổ tiên chung gần nhất của $x$ và $y$. Giả sử $x$ nằm trên chuỗi nặng chứa $z$ còn $y$ không nằm, thì $y$ chắc chắn nằm trong cây con của một nút con nhẹ của $z$, rõ ràng chuỗi nặng chứa $y$ chắc chắn sâu hơn, nên sẽ ưu tiên nhảy $y$ cho đến khi $y$ nhảy đến $z$. Nếu cả hai đều không nằm trên chuỗi nặng chứa $z$, khi nhảy lên tổng sẽ có một bên nhảy đến chuỗi nặng chứa $z$. Khi cả hai đều nằm trên chuỗi đó, trực tiếp duy trì khoảng即可. Như vậy, rõ ràng sẽ không cập nhật dư nút nào, cũng không có nút nào bị bỏ sót.

### Độ phức tạp thời gian:

1.  **Số lượng chuỗi nặng**
    Trên đường đi từ nút bất kỳ đến gốc, số lượng cạnh nhẹ không vượt quá $\log n$条, vì mỗi lần đi qua cạnh nhẹ, kích thước cây con ít nhất giảm một nửa, rõ ràng tối đa đi qua $\log n$条 cạnh nhẹ. Do đó, mỗi đường đi phân giải ra sẽ không quá $\log n$条 chuỗi nặng.

2.  **Phân tích độ phức tạp đơn lần thao tác**
    *   **Thao tác trên đường đi**: Mỗi chuỗi nặng thao tác khoảng qua cây đoạn thực hiện, độ phức tạp $O(\log n)$. Tối đa đi qua $\log n$条 chuỗi nặng, nên tổng độ phức tạp thời gian là $O(\log n) \times O(\log n) = O(\log^2 n)$。
    *   **Thao tác trên cây con**: Thao tác này chỉ cần thực hiện một lần cập nhật hoặc truy vấn khoảng của cây đoạn, độ phức tạp