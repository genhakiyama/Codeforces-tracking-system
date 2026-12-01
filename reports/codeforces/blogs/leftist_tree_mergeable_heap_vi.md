# 左偏树 - OI Wiki
- **Tác giả / Nguồn:** oi-wiki.org
- **Bài gốc:** https://oi-wiki.org/ds/leftist-tree

* [Cây lệch trái là gì?](#cay-lech-trai-la-gi)
* [Định nghĩa và tính chất của cây lệch trái](#dinh-nghia-va-tinh-chat-cua-cay-lech-trai)
* [Thao tác cốt lõi: Hợp nhất (merge)](#thao-tac-cot-loi-hop-nhat-merge)
* [Các thao tác khác của cây lệch trái](#cac-thao-tac-khac-cua-cay-lech-trai) 

  + [Chèn nút](#chen-nut)
  + [Xóa gốc](#xoa-goc)
  + [Xóa nút bất kỳ](#xoa-nut-bat-ky) 

    - [Cách làm](#cach-lam)
    - [Chứng minh độ phức tạp](#chung-minh-do-phuc-tap)
  + [Cộng/trừ một giá trị, nhân với một số dương cho toàn bộ đống](#cong-tru-mot-gia-tri-nhan-voi-mot-so-duong-cho-toan-bo-dong)
* [Các đống có thể hợp nhất khác](#cac-dong-co-the-hop-nhat-khac) 

  + [Đống ngẫu nhiên](#dong-ngau-nhien)
  + [Đống nghiêng](#dong-nghieng)
* [Bài tập ví dụ](#bai-tap-vi-du) 

  + [Bài tập mẫu](#bai-tap-mau)
  + [Bài toán trên cây](#bai-toan-tren-cay)
  + [「SCOI2011」Thao tác khó xử](#scoi2011thao-tac-kho-xu)
  + [「BOI2004」Sequence Dãy số](#boi2004sequence-day-so)
* [Tài liệu tham khảo](#tai-lieu-tham-khao)

# Cây lệch trái

## Cây lệch trái là gì?

**Cây lệch trái** giống như [**Pairing Heap**](../pairing-heap/), là một loại **đống có thể hợp nhất** (mergeable heap), có tính chất của đống và cho phép hợp nhất nhanh.

## Định nghĩa và tính chất của cây lệch trái

Với một cây nhị phân, chúng ta định nghĩa **nút ngoài** là nút có số con nhỏ hơn hai, và định nghĩa dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của một nút là số cạnh đi qua để đến nút ngoài gần nhất trong cây con của nó cộng thêm một. dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của nút rỗng là 0![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "0").

Lưu ý

Trong một số tài liệu, định nghĩa của dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") là dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") trong bài viết này trừ đi 1![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "1"). Lý do định nghĩa như vậy là để có thể bỏ qua một số bước kiểm tra rỗng khi viết code, nhưng cần lưu ý phải đặt trước dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của nút rỗng là −1![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "-1"). Trong bài viết này, tất cả các đoạn code đều sử dụng **định nghĩa nút rỗng có dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") là −1![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "-1")**, vui lòng chú ý sự khác biệt so với định nghĩa dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") trong phần văn bản.

Cây lệch trái là một cây nhị phân, không chỉ có tính chất của đống mà còn "lệch trái": dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của con trái mỗi nút đều lớn hơn hoặc bằng dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của con phải.

Do đó, dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của mỗi nút trong cây lệch trái đều bằng dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của con phải cộng thêm một.

Cần lưu ý rằng dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") không phải là độ sâu, **độ sâu của cây lệch trái không được đảm bảo**, một chuỗi các cạnh hướng sang trái cũng thỏa mãn định nghĩa của cây lệch trái.

## Thao tác cốt lõi: Hợp nhất (merge)

Khi hợp nhất hai đống, do phải thỏa mãn tính chất đống, trước tiên chọn gốc có giá trị nhỏ hơn (cho tiện lợi, bài viết này thảo luận về đống nhỏ) làm nút gốc của đống sau khi hợp nhất, sau đó lấy con trái của gốc này làm con trái của đống sau khi hợp nhất, đệ quy hợp nhất con phải của nó với đống còn lại, làm con phải của đống sau khi hợp nhất. Để thỏa mãn tính chất lệch trái, sau khi hợp nhất, nếu dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của con trái nhỏ hơn dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của con phải, thì hoán đổi hai con.

Mã tham khảo:

Thực hiện

|  |  |
| --- | --- |
| ```  1 2 3 4 5 6 7 8 9 ``` | ```  int  merge(int  x,  int  y)  { if  (! x  ||  ! y)  return  x  |  y;  // Nếu một đống rỗng thì trả về đống còn lại  if  (t[x]. val  >  t[y]. val)  swap(x,  y);  // Lấy giá trị nhỏ hơn làm gốc  t[x]. rs  =  merge(t[x]. rs,  y);  // Đệ quy hợp nhất con phải với đống còn lại  if  (t[t[x]. rs]. d  >  t[t[x]. ls]. d)  swap(t[x]. ls,  t[x]. rs);  // Nếu không thỏa mãn tính chất lệch trái thì hoán đổi con trái và con phải  t[x]. d  =  t[t[x]. rs]. d  +  1;  // Cập nhật dist  return  x;} ``` |

Do tính chất lệch trái, mỗi lần đệ quy xuống một tầng, dist![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của nút gốc một trong hai đống sẽ giảm đi 1![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "1"), và với một cây nhị phân có 𝑛![](data:image/gif;base64,R0lGODlhAQ

1. 𝑥![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "x") là con phải của 𝑦![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "y"), lúc này 𝑦![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "y") có **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") ban đầu bằng **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") ban đầu của 𝑥![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "x") cộng một.
2. 𝑥![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "x") là con trái của 𝑦![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "y"), do **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của nút giảm tối đa một, nên chỉ khi **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") ban đầu của hai con của 𝑦![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "y") bằng nhau lúc đó (lúc này **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") của con trái giảm một sẽ dẫn đến việc hai con đổi chỗ cho nhau) mới tiếp tục đệ quy xuống, do đó **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") ban đầu của 𝑦![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "y") vẫn là **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") ban đầu của 𝑥![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "x") cộng một.

Vậy ta được: mỗi lần đệ quy một lớp, **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}") ban đầu của 𝑥![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "x") sẽ tăng một, do đó tối đa đệ quy 𝑂(log⁡𝑛)![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "O(\log n)") lớp.

### Toàn bộ heap cộng/trừ một giá trị, nhân với một số dương

Thực tế các phép toán có thể đánh dấu (lazy tag)且 không thay đổi kích thước tương đối đều được.

Đánh dấu tại gốc, khi xóa gốc/hợp nhất heap (truy cập con) thì đẩy thẻ (pushdown) xuống即可:

实现

|  |  |
| --- | --- |
| ```   1  2  3  4  5  6  7  8  9 10 11 12 13 14 ``` | ```  int  merge(int  x,  int  y)  { if  (! x  ||  ! y)  return  x  |  y;  if  (t[x]. val  >  t[y]. val)  swap(x,  y);  pushdown(x);  t[x]. rs  =  merge(t[x]. rs,  y);  if  (t[t[x]. rs]. d  >  t[t[x]. ls]. d)  swap(t[x]. ls,  t[x]. rs);  t[x]. d  =  t[t[x]. rs]. d  +  1;  return  x;} int  pop(int  x)  { pushdown(x);  return  merge(t[x]. ls,  t[x]. rs);} ``` |

## Các heap có thể hợp nhất khác

### Randomized Heap (Đống ngẫu nhiên)

实现

|  |  |
| --- | --- |
| ```  1 2 3 4 5 6 7 8 ``` | ```  int  merge(int  x,  int  y)  { if  (! x  ||  ! y)  return  x  |  y;  if  (t[y]. val  <  t[x]. val)  swap(x,  y);  if  (rand()  &  1)  // 随机选择是否交换左右子节点  swap(t[x]. ls,  t[x]. rs);  t[x]. ls  =  merge(t[x]. ls,  y);  return  x;} ``` |

Có thể thấy phương pháp thực hiện này khác biệt duy nhất chính là sử dụng số ngẫu nhiên để thực hiện hợp nhất, như vậy có thể bỏ qua các tính toán liên quan đến **dist**![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "\mathrm{dist}"). Và độ phức tạp thời gian trung bình cũng là 𝑂(log⁡𝑛)![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "O(\log n)"), chứng minh chi tiết có thể tham khảo [Randomized Heap](https://cp-algorithms.com/data_structures/randomized_heap.html).

### Skew Heap (Đống nghiêng)

Skew Heap là dạng thích ứng (self-adjusting) của Leftist Tree. Khi hợp nhất hai heap, nó vô điều kiện hoán đổi tất cả các nút trên đường hợp nhất, để cố gắng duy trì sự cân bằng. Theo phân tích均摊 (amortized analysis), độ phức tạp của chèn, hợp nhất, xóa giá trị nhỏ nhất của Skew Heap tự顶向下 (top-down) là 𝑂(log⁡𝑛)![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "O(\log n)")[1](#fn:ref1).

## Ví dụ bài tập

### Bài mẫu (Template)

[luogu P3377【模板】左偏树（可并堆）](https://www.luogu.com.cn/problem/P3377)

[Monkey King](https://www.luogu.com.cn/problem/P1456)

[罗马游戏 (Trò chơi La Mã)](https://www.luogu.com.cn/problem/P2713)

Cần lưu ý:

1. Trước khi hợp nhất phải kiểm tra xem đã ở trong cùng một heap chưa.
2. Độ sâu của Leftist Tree có thể đạt 𝑂(𝑛)![](data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7 "O(n)"), do đó tìm gốc của heap chứa một điểm phải dùng DSU (并查集)维护, 不能直接暴力跳父亲 (nhảy cha brute-force). (Mặc dù nhiều bài data yếu, nhảy cha brute-force vẫn AC……) (Khi dùng DSU维护根时要保证原根指向新根，新根指向自己。)

Mã tham khảo Roman Game (Trò chơi La Mã)

|  |  |
| --- | --- |
| ```   1  2  3  4  5  6  7  8  9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52 53 54 55 56 57 58 59 60 61 62 63 64 65 66 67 68 69 70 71 72 73 74 75 76 ``` | ```  #include   using  namespace  std; constexpr  int  N  =  1000010; struct  Node  { int  val,  ls,  rs,  d;  Node()  { val  =  ls  =  rs  =  0;  d  =  -1;  }  Node(int  v)  { val  =  v;  ls  =  rs  =  d  =  0;  }}  t[N]; int  merge(int  x,  int  y)  { if  (! x  ||  ! y)  return  x  |  y;  if  (t[x]. val  >  t[y]. val)  swap(x,  y);  t[x]. rs  =  merge(t[x]. rs,  y);  if  (t[t[x]. rs]. d  >  t[t[x]. ls]. d)  swap(t[x]. ls,  t[x]. rs);  t[x]. d  =  t[t[x]. rs]. d  +  1;  return  x;} int  f[N];// 查找 int  find(int  x)  { return  x  ==  f[x]  ?  x  :  f[x]  =  find(f[x]);  } bool  kill[N]; int  main()  { ios:: sync_with_stdio(false);  cin. tie(nullptr);  int  n;  cin  >>  n;  for  (int  i  =  1;  i  <=  n;  ++ i)  { int  v;  cin  >>  v;  t[i]  =  Node(v);  f[i]  =  i;  }  int  m;  cin  >>  m;  int  x,  y;  char  op;  while  (m --)  { cin  >>  op;  if  (op  ==  'M')  { cin  >>  x  >>  y;  if  (kill[x]  ||  kill[y])  continue;  x  =  find(x);  y  =  find(y);  if  (x  !=  y)  f[x]  =  f[y]  =  merge(x,  y);  }  else  { cin  >>  x;  if  (! kill[x])  { x  =  find(x);  kill[x]  =  true;  f[x]  =  f[t[x]. ls]  =  f[t[x]. rs]  =  merge(t[x]. ls,  t[x]. rs);  // 由于堆中的点会 find 到 x，所以 f[x] 也要修改  cout  <<  t[x]. val  <<  '\n';  }  else  cout  <<  "0 \n ";  }  }  return  0;} ``` |

### Bài toán trên cây

[「APIO2012」派遣 (Dispatching)](https://www.luogu.com.cn/problem/P1552)

[「JLOI2015」城池攻占 (Chiến chiếm thành trì)](https://loj.ac/problem/2107)

Loại bài này thường là mỗi nút维护一个堆, 与儿子合并, 依题意弹出、修改、计算答案, 有点像线段树合并的类似题目。

Mã tham khảo City Capture (Chiến chiếm thành trì)

|  |  |
| --- | --- |

| ```   1  2  3  4  5  6  7  8  9  10  11  12  13  14  15  16  17  18  19  20  21  22  23  24  25  26  27  28  29  30  31  32  33  34  35  36  37  38  39  40  41  42  43  44  45  46  47  48  49  50  51  52  53  54  55  56  57  58  59  60  61  62  63  64  65  66  67  68  69  70  71  72  73  74  75  76  77  78  79  80  81  82  83  84  85  86  87  88  89  90  91  92  93  94  95  96  97  98  99 100 101 102 103 104 105 106 107 108 109 110 111 112 113 114 115 116 117 118 119 120 121 122 123 124 ``` | ```  #include   using  namespace  std; using  ll  =  long  long; constexpr  int  N  =  300010; struct  Node  { int  ls,  rs,  d;  ll  val,  add,  mul;  Node()  { ls  =  rs  =  0;  d  =  -1;  val  =  add  =  0;  mul  =  1;  }  Node(int  v)  { ls  =  rs  =  d  =  0;  val  =  v;  add  =  0;  mul  =  1; }}  t[N]; int  head[N],  nxt[N],  to[N],  cnt; int  n,  m,  p[N],  f[N],  a[N],  dep[N],  c[N],  ans1[N],  ans2[N];  // p là đỉnh heap tương ứng với mỗi nút trên cây ll  h[N],  b[N]; void  add(int  u,  int  v)  { nxt[++ cnt]  =  head[u];  head[u]  =  cnt;  to[cnt]  =  v;} void  madd(int  u,  ll  x)  { t[u]. val  +=  x;  t[u]. add  +=  x;} void  mmul(int  u,  ll  x)  { t[u]. val  *=  x;  t[u]. add  *=  x;  t[u]. mul  *=  x;} void  pushdown(int  x)  { // Tương tự đẩy xuống lazy tag của cây đoạn  mmul(t[x]. ls,  t[x]. mul);  madd(t[x]. ls,  t[x]. add);  mmul(t[x]. rs,  t[x]. mul);  madd(t[x]. rs,  t[x]. add);  t[x]. add  =  0;  t[x]. mul  =  1;} int  merge(int  x,  int  y)  { if  (! x  ||  ! y)  return  x  |  y;  if  (t[x]. val  >  t[y]. val)  swap(x,  y);  pushdown(x);  t[x]. rs  =  merge(t[x]. rs,  y);  if  (t[t[x]. rs]. d  >  t[t[x]. ls]. d)  swap(t[x]. ls,  t[x]. rs);  t[x]. d  =  t[t[x]. rs]. d  +  1;  return  x;} int  pop(int  x)  { pushdown(x);  return  merge(t[x]. ls,  t[x]. rs);} void  dfs(int  u)  { for  (int  i  =  head[u];  i;  i  =  nxt[i])  { int  v  =  to[i];  dep[v]  =  dep[u]  +  1;  dfs(v);  }  while  (p[u]  &&  t[p[u]]. val  <  h[u])  { ++ ans1[u];  ans2[p[u]]  =  dep[c[p[u]]]  -  dep[u];  p[u]  =  pop(p[u]);  }  if  (a[u])  mmul(p[u],  b[u]);  else  madd(p[u],  b[u]);  if  (u  >  1)  p[f[u]]  =  merge(p[u],  p[f[u]]);  else  while  (p[u])  { ans2[p[u]]  =  dep[c[p[u]]]  +  1;  p[u]  =  pop(p[u]);  }} int  main()  { ios:: sync_with_stdio(false);  cin. tie(nullptr);  cin  >>  n  >>  m;  for  (int  i  =  1;  i  <=  n;  ++ i)  cin  >>  h[i];  for  (int  i  =  2;  i  <=  n;  ++ i)  { cin  >>  f[i]  >>  a[i]  >>  b[i];  add(f[i],  i);  }  for  (int  i  =  1;  i  <=  m;  ++ i)  { int  v;  cin  >>  v  >>  c[i];  t[i]  =  Node(v);  p[c[i]]  =  merge(i,  p[c[i]]);  }  dfs(1);  for  (int  i  =  1;  i  <=  n;  ++ i)  cout  <<  ans1[i]  <<  '\n';  for  (int  i  =  1;  i  <=  m;  ++ i)  cout  <<  ans2[i]  <<  '\n';  return  0;} ``` |

### [「SCOI2011」Thao tác rắc rối](https://loj.ac/problem/2441)

Trước hết, để tìm đỉnh heap (heap top) của heap chứa một nút, cần sử dụng **Disjoint Set Union (DSU / Parallel Union-Find)**, không thể nhảy lên theo cha một cách vét cạn (brute force).

Xét lại truy vấn đơn điểm (single point query), nếu dùng phương pháp thông thường đánh dấu (lazy tag), thì cần truy vấn tổng các dấu hiệu trên đường từ nút đó đến gốc, độ phức tạp tệ nhất có thể đạt $O(n)$. Nếu chỉ có đỉnh heap mới có dấu hiệu thì có thể truy vấn nhanh, nhưng làm sao để đạt được điều đó?

Có thể dùng cách tương tự **heuristic merge (hợp nhất theo heuristic / small-to-large merging)**: mỗi lần hợp nhất, đẩy dấu hiệu của heap nhỏ hơn xuống tận cùng mọi nút (brute force push down), sau đó lấy dấu hiệu của heap lớn hơn làm dấu hiệu của heap sau khi hợp nhất. Do sau khi hợp nhất vẫn còn dấu hiệu của heap kia, nên heap nhỏ khi đẩy dấu hiệu xuống cần đẩy (dấu hiệu của nó trừ đi dấu hiệu của heap kia). Vì mỗi nút mỗi lần bị hợp nhất, kích thước heap chứa nó ít nhất tăng gấp đôi, nên mỗi nút tối đa bị đẩy dấu hiệu $O(\log n)$ lần, tổng độ phức tạp đẩy dấu hiệu vét cạn là $O(n \log n)$.

Tiếp theo xét phép cộng đơn điểm (point add): xóa nút đó ra, cập nhật giá trị, sau đó chèn lại là được.

Rồi đến giá trị lớn nhất toàn cục (global maximum), có thể dùng một **cây cân bằng (balanced BST) / heap hỗ trợ xóa nút tùy ý (như Leftist Tree) / multiset** để duy trì đỉnh heap của từng heap.

1. Đẩy vét cạn dấu hiệu của heap có số nút nhỏ hơn, hợp nhất hai heap, cập nhật `size`, `tag`, xóa khỏi `multiset` các đỉnh heap không còn tồn tại sau khi hợp nhất...

Trang này được cập nhật lần cuối vào: 2026/11/4 20:10:15, [Lịch sử cập nhật](https://github.com/OI-wiki/OI-wiki/commits/master/docs/ds/leftist-tree.md)  
Phát hiện lỗi? Muốn cùng hoàn thiện? [Sửa trang này trên GitHub!](https://oi-wiki.org/edit-landing/?ref=/ds/leftist-tree.md "edit.link.title")  
Người đóng góp cho trang này: [ouuan](https://github.com/ouuan), [Tiphereth-A](https://github.com/Tiphereth-A), [HeRaNO](https://github.com/HeRaNO), [Yanjun-Zhao](https://github.com/Yanjun-Zhao), [firefly-zjyjoe](https://github.com/firefly-zjyjoe), [Henry-ZHR](https://github.com/Henry-ZHR), [Ir1d](https://github.com/Ir1d), [JiZiQian](https://github.com/JiZiQian), [ksyx](https://github.com/ksyx), [Xeonacid](https://github.com/Xeonacid), [aofall](https://github.com/aofall), [c-forrest](https://github.com/c-forrest), [CoelacanthusHex](https://github.com/CoelacanthusHex), [Early0v0](https://github.com/Early0v0), [Enter-tainer](https://github.com/Enter-tainer), [FFjet](https://github.com/FFjet), [iamtwz](https://github.com/iamtwz), [kenlig](https://github.com/kenlig), [llleixx](https://github.com/llleixx), [Marcythm](https://github.com/Marcythm), [Persdre](https://github.com/Persdre), [shuzhouliu](https://github.com/shuzhouliu), [StudyingFather](https://github.com/StudyingFather)  
Toàn bộ nội dung của trang này được cung cấp theo các điều khoản của giấy phép **[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.zh)** và **[SATA](https://github.com/zTrix/sata-license)**, các điều khoản bổ sung cũng có thể được áp dụng