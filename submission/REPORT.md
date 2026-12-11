# Báo cáo Day 25 · SRE cho gateway CSKH

LeQuangVinh · MSSV 2A202603363 · Cohort K5, L3/L4 Track 2
Máy đo: Intel Core i7-1355U, 10 lõi / 12 luồng, Windows 11 Home Single Language, Python 3.12.10. Các lượt dùng workload chính thức, seed 25. Bảng dùng dấu chấm thập phân.

## Phần A: SLI, SLO và baseline

**A1.** Availability tính bằng số HTTP 200 chia cho toàn bộ request, kể cả request bị từ chối. Trên request thành công, TTFT đo từ lúc gateway nhận request đến token đầu của provider, bao gồm chờ slot và retry. TPOT đo khoảng cách trung bình giữa các token sau token đầu. Người dùng có thể chờ lâu mới thấy phản hồi dù phần trả lời sau đó chạy đều. Harness đo trong gateway, chưa đo thời điểm trình duyệt vẽ token. Giữ các mục tiêu 800 ms, 99% và 30 ngày trong [slo.json](slo.json). Good rate đếm request vừa thành công vừa đạt 800 ms trên toàn bộ lượt gửi.

**A2.** Baseline cuối có 137/137 thành công, error rate 0%, good rate 100%. TTFT p50/p95/p99 là 140/203/313 ms, TPOT p50/p95 là 8.58/9.1 ms/token. Lọc HTTP 200 trong JSONL, sắp xếp TTFT tăng dần, lấy phần tử chỉ số 130 (từ 0) thu được 203 ms, khớp summary. Goodput quy theo cửa sổ phát tải 15 giây là 9.13 req/s. Mẫu 15 giây chỉ mô tả lượt chạy này. [Request log](../results/baseline.requests.jsonl) · [Baseline](../results/baseline.json)

**A3.** Budget lỗi bằng 1% tổng số request. Với tải đều, 30 × 24 × 60 × 0,01 = **432 phút** mất dịch vụ hoàn toàn tương đương. Ở 300 request/phút, budget là **129.600 request lỗi**. Khi lưu lượng biến thiên, cùng số phút gián đoạn có thể tiêu hao các phần budget khác nhau.

## Phần B: Resilience dưới chaos

**B1.** Mỗi ô ghi success / p95 TTFT (ms, chỉ tính thành công) / số lần gọi provider trên mỗi client request. Dấu — ứng với không có thành công để tính percentile.

| Thay đổi tích lũy | 20% lỗi | Sập model chính | Rate limit |
|---|---|---|---|
| [Starter](../results/before/chaos.json) | 76.81% / 157 / 1 | 0% / — / 1 | 85.19% / 203 / 1 |
| [Fallback](../results/fallback/chaos.json) | 91.3% / 156 / 1.19 | 100% / 94 / 2 | 85.19% / 172 / 1.17 |
| [Thêm breaker](../results/breaker/chaos.json) | 91.3% / 172 / 1.19 | 100% / 79 / 1.13 | 85.19% / 187 / 1.12 |
| [Thêm retry và jitter](../results/retry/chaos.json) | 100% / 172 / 1.29 | 100% / 109 / 1.2 | 85.19% / 1172 / 1.16 |
| [Cuối, có admission](../results/chaos.json) | 100% / 188 / 1.29 | 100% / 109 / 1.2 | 88.89% / 1141 / 1.28 |

Fallback phục hồi availability nhưng mỗi lượt outage ban đầu thử cả hai model. Breaker riêng từng model mở sau 5 lỗi liên tiếp, cho một probe sau 2 giây. Ngưỡng liên tiếp tránh phản ứng thái quá với lỗi rải rác. Cooldown hạn chế probe khi provider vẫn sập. Lock bảo vệ chuyển trạng thái, số thế hệ loại kết quả trả muộn từ trước lần chuyển trạng thái. Fallback có độ trễ thấp hơn, chất lượng câu trả lời của nó chưa được lab đo.

**B2.** Retry 502/503/504 khi lỗi upstream có thể thoáng qua và 429 có chỉ dẫn chờ. Lỗi 400/401 cần sửa request hoặc thông tin xác thực. Thử lại nguyên request chỉ tốn quota. Giới hạn hai lần gọi mỗi model. Jitter lấy đều từ 0 đến trần backoff tăng gấp đôi, bắt đầu 40 ms và tối đa 200 ms. Với cấu hình hai lần gọi, chỉ khoảng jitter đầu được dùng. Harness gom stream rồi trả một response cho client. Khi áp dụng cho SSE chuyển tiếp thực, cần chặn retry sau token đã gửi và có idempotency cho thao tác có tác dụng phụ.

**B3.** Ở rate limit, starter thành công 85,19% với p95 203 ms. Policy cuối thành công 88.89%, p95 1141 ms, good rate 81.48%, amplification 1.28×. Chọn tôn trọng thời gian tối thiểu do provider báo rồi mới thêm jitter. Một lần chờ ≥1 giây có thể cứu response nhưng request đó đã lỡ mục tiêu TTFT. Log rate limit ghi nhận 6 request thành công sau nhiều lần gọi, trong đó 6 trễ hơn 800 ms. [Log rate limit](../results/chaos-ratelimit.requests.jsonl)

Quota theo key dùng chung giữa hai model nên đổi model cũng có thể gặp 429. Hook hiện tại không nhận deadline toàn request; timeout trong CONFIG áp dụng từng cuộc gọi. Production cần deadline đầu cuối và ngân sách retry dùng chung. [Chaos cuối](../results/chaos.json)

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Với 6 slot, dành một phần công suất cho luồng thông thường khi tenant khác gửi 30 req/s. Chọn refill **9 req/s** cho mỗi tenant và burst **16 request** để hấp thụ cụm đến ngắn. Lượt đầu dùng refill 8, burst 12, cap 11: log baseline có 13/137 lượt bị giới hạn quota. Nới refill lên 9 và burst lên 16 để giữ lưu lượng danh nghĩa 8 req/s khi đến theo cụm; giữ trần 9 dưới công suất một provider để chia sẻ với tenant bình thường. Nới cap lên 13 vì ở 12 req/s lần đầu đã có một request trượt dù p95 chỉ 391 ms. [Baseline thử đầu](https://github.com/lequangvinh21/K5-L3L4-Track2-Day25-LeQuangVinh-2A202603363-Site-Reliability-Engineering-for-AI/blob/21635c60f12dcea0635cf456cf18fdd8069391d8/results/baseline.json) · [Ramp thử đầu](https://github.com/lequangvinh21/K5-L3L4-Track2-Day25-LeQuangVinh-2A202603363-Site-Reliability-Engineering-for-AI/blob/21635c60f12dcea0635cf456cf18fdd8069391d8/results/ramp.csv)

Bucket khởi đầu đầy, refill theo đồng hồ monotonic, giới hạn bằng burst và trừ token trong cùng critical section. Giới hạn **13 request đang xử lý** cho phép một hàng đợi ngắn sau 6 slot. Chặn dựa trên inflight giúp gateway mở lại ngay khi công việc hoàn tất. Giá trị p95 của các lượt thành công có thể cũ khi hầu hết request mới bị từ chối.

| Lượt | Tenant | Gửi | Thành công | Tốt | p95 TTFT (ms) |
|---|---|---:|---:|---:|---:|
| [Starter](../results/before/fairness.json) | shop | 36 | 94.44% | 11.11% | 9985 |
| [Starter](../results/before/fairness.json) | noisy | 305 | 85.25% | 4.92% | 9906 |
| [Bucket](../results/bucket/fairness.json) | shop | 36 | 100% | 100% | 657 |
| [Bucket](../results/bucket/fairness.json) | noisy | 305 | 29.84% | 29.18% | 781 |
| [Cuối](../results/fairness.json) | shop | 36 | 94.44% | 94.44% | 375 |
| [Cuối](../results/fairness.json) | noisy | 305 | 32.46% | 32.46% | 516 |

**C2.** Với policy cuối, gateway trả 503 do shedding cho 2 request shop và 7 noisy; bucket từ chối lần lượt 0 và 199. Từ chối sớm giải phóng tải trước khi chiếm slot và bảo vệ thời gian chờ của các request đã nhận. Các lượt 429/503 này vẫn tiêu budget availability. Bước đọc inflight và tăng bộ đếm thuộc hai critical section trong gateway, nên giới hạn là xấp xỉ khi có tranh chấp. [Log fairness](../results/fairness.requests.jsonl)

**C3.** Ba replica với bucket bộ nhớ độc lập có thể cấp cùng tenant gấp ba refill và burst nếu cân bằng tải qua cả ba. Dùng Redis với Lua để đọc, refill và trừ token nguyên tử theo tenant. Với LLM, dự trù input và output tokens trước admission, đối soát usage thực sau khi hoàn thành; đặt chính sách khi Redis lỗi theo mức ưu tiên của tenant.

## Phần D: Capacity, đầu gối, Little's law

**D1.** Open-loop giữ lịch đến độc lập với tốc độ hoàn tất nên vẫn bộc lộ hàng đợi khi provider chậm. Harness đánh dấu knee ở bậc đầu có good rate dưới 99%, kể cả lỗi admission. Starter: 16 req/s. Cuối: 16 req/s. Bậc 28 giữ 100.0% đỉnh goodput. [Ramp trước](../results/before/ramp.csv) · [Ramp sau](../results/ramp.csv) · [Tổng hợp](../results/ramp_meta.json)

| Offered req/s | Good req/s trước | Good req/s sau | p95 trước (ms) | p95 sau (ms) | Thành công sau |
|---:|---:|---:|---:|---:|---:|
| 4 | 3.5 | 3.5 | 157.0 | 156.0 | 100% |
| 8 | 6.33 | 6.33 | 219.0 | 187.0 | 100% |
| 12 | 11.83 | 11.83 | 406.0 | 406.0 | 100% |
| 16 | 16.83 | 16.33 | 797.0 | 610.0 | 93.33% |
| 20 | 7.0 | 16.17 | 1640.0 | 594.0 | 83.62% |
| 24 | 7.33 | 16.17 | 3265.0 | 688.0 | 66.9% |
| 28 | 3.0 | 16.67 | 5531.0 | 671.0 | 56.5% |

**D2.** Với biên đo là các slot decode, Little cho λ ≈ 6/E[W_slot] khi 6 slot bận. Log không đo riêng thời điểm lấy slot. Baseline cho mean total_ms **416.0 ms** trên request thành công, gồm cả chờ slot và overhead. Dùng làm proxy bảo thủ cho W được **14.4 req/s**, so với đỉnh goodput **16.67 req/s**. Để loại phần xếp hàng khỏi ước lượng, lấy trung bình (output_tokens − 1) × TPOT trong log được 272.9 ms cho đoạn từ token đầu đến token cuối. Cộng 120 ms xử lý token đầu kỳ vọng của mock khi không chaos cho E[W_slot] ≈ 0.393 s và λ ≈ 15.3 req/s. Đây là ước lượng kết hợp đo và mô hình. Theo tham số mock, thời gian giữ slot kỳ vọng riêng cho 32 token là khoảng 0,12 + 31 × 0,008 = 0,368 s, tương ứng 16,3 req/s trước overhead. Goodput theo cửa sổ phát 6 giây còn chịu burst, drain và tiêu chí TTFT. [Log baseline](../results/baseline.requests.jsonl) · [Provider](../vlab/provider.py)

**D3.** 12 req/s là bậc cao nhất đạt good rate ≥99% ở lượt cuối. Với mix request như ramp, chia tải đều, quota/key và provider độc lập cho từng shard, cần ít nhất ceil(60/12) = **5 provider replica**. Đề xuất **5 gateway replica**, mỗi gateway nối một provider như đơn vị đã đo; thêm một cặp nếu phải giữ tải khi mất một cặp. Chưa benchmark CPU gateway độc lập hay kiến trúc nhiều replica. Cần kiểm chứng bằng ramp 60 req/s với cùng phân bố tenant trước khi cam kết SLO.

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Burn = (tổng lỗi / tổng request trong cửa sổ) / 0,01. Rule yêu cầu **cả hai** cửa sổ vượt ngưỡng. Với lưu lượng đều, phần budget tháng bị tiêu ở ngưỡng là burn × số phút cửa sổ dài / 43.200. Page-fast 14,4× ở 60/5 phút tương ứng **2%**; page-slow 6× ở 360/30 phút tương ứng **5%**; ticket 1× ở 4.320/360 phút tương ứng **10%**. Cửa sổ ngắn xác nhận sự cố còn hoạt động. Replay có lưu lượng ngày/đêm: page fast ở +34 phút, page slow +273 phút, ticket chronic +2.200 phút, chronic và blip đều không page, noise_pages từ 5 xuống 0. [Starter](../results/before/alerts.json) · [Replay cuối](../results/alerts.json)

**E2. Runbook page-fast**

1. On-call xác nhận cả hai cửa sổ, tổng request và số lỗi để loại vấn đề telemetry. Khoanh tenant, model, mã HTTP, thời điểm bắt đầu và budget đã tiêu. Kiểm p95 TTFT, good rate và lượng request bị shed.
2. Nhóm log theo tenant, reason, model và attempts; nối correlation_id với trace_id. Phân biệt provider_503 với shed, provider_429 với tenant_rate_limit. Kiểm tỷ lệ fallback và số lần gọi provider/request. [Ví dụ request log](../results/fairness.requests.jsonl) · [Span mẫu](../results/baseline.spans.jsonl)
3. Nếu 503 tập trung ở model chính, thử một request qua fallback, xác minh sức chứa và chất lượng tối thiểu, chuyển tải theo đợt. Nếu attempts tăng cùng lỗi, giảm retry. Với 429, kiểm tra quota theo key và retry-after. Nếu một tenant lấn tải, siết quota tenant đó trước khi giảm admission toàn hệ thống.
4. Sau mỗi thay đổi, theo dõi cả availability, goodput và p95 theo tenant; hoàn tác nếu lỗi tăng hoặc fallback quá tải. Escalate cho chủ provider nếu fallback cũng lỗi, hoặc cho incident commander nếu burn ngắn tiếp tục vượt ngưỡng sau can thiệp.
5. Khi burn ngắn hạ và probe chính thành công, tăng tải trở lại từng bước. Đóng sau khi cả hai cửa sổ ổn định dưới ngưỡng, TTFT và availability phục hồi, backlog đã rút. Ghi timeline, thay đổi và người theo dõi hậu kiểm.

**E3. Postmortem mô phỏng — fast_burn**

- **Tác động.** Từ phút 7.800, tỷ lệ lỗi cấu hình 25% trong 60 phút. Phần lỗi vượt nền tiêu **4,66%** budget tháng theo lưu lượng replay. Không có phân rã theo tenant trong dữ liệu này.
- **Timeline.** Phút 7.800 bắt đầu lỗi; 7.834 có page đầu tiên; 7.860 kết thúc khoảng lỗi theo lịch mô phỏng. Replay không ghi một thao tác giảm thiểu hoặc thời điểm xác nhận của con người.
- **Nguyên nhân.** Bộ sinh đưa tỷ lệ lỗi cao vào lịch sử. Trong hệ thống thật, mất công suất provider là một giả thuyết cần kiểm tra qua model, status và attempt; chuỗi tỷ lệ lỗi một mình chưa chứng minh nguyên nhân đó.
- **Hiệu quả và thiếu sót.** Luật phát hiện sự cố kéo dài mà bỏ qua blip. Độ trễ phát hiện để lại 34 phút tiêu budget trước page. Quy mô người dùng ảnh hưởng và thời gian phản ứng sau page chưa được đo.
- **Hành động.** Chủ gateway bổ sung dashboard theo reason/model trước buổi diễn tập kế tiếp. SRE on-call chạy diễn tập fallback và ghi thời điểm nhận page, thao tác, phục hồi. Chủ alert replay các ứng viên rút ngắn detection delay và chỉ chấp nhận cấu hình vẫn giữ noise_pages=0 trên lịch sử thử. [Incident và delay](../results/alerts.json)

**Tự kiểm cuối.** Các ngưỡng định lượng R2/R3/R4/R5 đạt 13/13, 8/8, 5/5, 12/12 trong lượt chạy cục bộ. Labkit kiểm tra hình thức thành công. Pytest chính thức: 3 PASS, 2 FAIL. Hai assertion ở test_smoke.py dòng 62 và 80 yêu cầu hành vi starter: outage trả 503 và blip gây page kèm nhiễu. Policy cuối trả 200 qua fallback và replay có 0 page nhiễu. [Smoke test](../tests/test_smoke.py)

## Ghi chú dùng AI

Codex trực tiếp triển khai policy, cấu hình cảnh báo, chạy benchmark, phân tích log, soạn báo cáo và kiểm tra bài theo yêu cầu của sinh viên. Các bảng được tính từ output harness; p95 được tính lại độc lập từ JSONL. Kết quả là phép đo trên máy lab, phần ước lượng replica và giả thuyết postmortem là lập luận. Điểm chính thức do giảng viên chấm.
