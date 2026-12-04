import type { DraftTemplate } from '../types';
import { courtParty, placeDate } from './parts';

// Đơn xin xét xử vắng mặt — căn cứ Điều 227, Điều 228 Bộ luật Tố tụng dân sự 2015.

const head = placeDate('chung');
const applicant = courtParty({
  id: 'ndn',
  label: 'Người làm đơn',
  group: 'nguoi-don',
  required: true,
  nameHint: 'Họ tên đương sự hoặc người đại diện hợp pháp.',
  addressHint: 'Nơi cư trú hoặc trụ sở.',
});

export const donXinXetXuVangMat: DraftTemplate = {
  id: 'don-xin-xet-xu-vang-mat',
  version: 1,
  title: 'Đơn xin xét xử vắng mặt',
  category: 'Tố tụng dân sự',
  description: 'Đề nghị Tòa án tiến hành xét xử vắng mặt khi đương sự không thể trực tiếp tham gia phiên tòa.',
  source: { kind: 'reference', basis: 'Điều 227, Điều 228 Bộ luật Tố tụng dân sự 2015' },
  groups: [
    { id: 'chung', label: 'Tòa án & vụ án' },
    { id: 'nguoi-don', label: 'Người làm đơn' },
    { id: 'noi-dung', label: 'Lý do & quan điểm giữ nguyên' },
    { id: 'ky-ten', label: 'Ký tên' },
  ],
  fields: [
    ...head.fields,
    { id: 'toa_an', label: 'Tòa án nhận đơn', kind: 'text', group: 'chung', required: true, blank: 40, placeholder: 'khu vực 1 - Hà Nội' },
    { id: 'vu_an', label: 'Tên vụ án & số thụ lý', kind: 'text', group: 'chung', required: true, blank: 44, placeholder: 'Tranh chấp hợp đồng vay tài sản — Thụ lý số …' },
    { id: 'ngay_xet_xu', label: 'Ngày mở phiên tòa', kind: 'date', group: 'chung', required: true },
    { id: 'tu_cach', label: 'Tư cách tố tụng', kind: 'text', group: 'nguoi-don', required: true, blank: 32, placeholder: 'Nguyên đơn / Bị đơn' },
    ...applicant.fields,
    {
      id: 'ly_do',
      label: 'Lý do xin vắng mặt',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      hint: 'Trình bày lý do không thể có mặt tại phiên tòa (ở xa, công tác, lý do sức khỏe…).',
    },
    {
      id: 'quan_diem',
      label: 'Quan điểm giải quyết vụ án',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      placeholder: 'Tôi giữ nguyên toàn bộ yêu cầu khởi kiện và các lời khai đã nộp tại Tòa án…',
      hint: 'Khẳng định giữ nguyên hay bổ sung ý kiến đã trình bày trong hồ sơ để Hội đồng xét xử xem xét.',
    },
    { id: 'nguoi_ky', label: 'Họ tên người ký', kind: 'text', group: 'ky-ten', required: true, blank: 22 },
  ],
  blocks: [
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN XIN XÉT XỬ VẮNG MẶT' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, 'Tòa án nhân dân ', { field: 'toa_an' }] },
    ...applicant.blocks,
    { type: 'para', indent: true, runs: ['Là ', { field: 'tu_cach' }, ' trong vụ án: ', { field: 'vu_an' }, '.'] },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Theo quyết định/giấy triệu tập của Tòa án, phiên tòa sẽ được mở vào ', { field: 'ngay_xet_xu' }, '. Vì lý do sau đây nên tôi không thể trực tiếp tham gia phiên tòa:'],
    },
    { type: 'field', field: 'ly_do', indent: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Căn cứ khoản 1 Điều 228 Bộ luật Tố tụng dân sự 2015, tôi làm đơn này đề nghị Tòa án tiến hành xét xử vắng mặt tôi. Về nội dung giải quyết vụ án, quan điểm của tôi như sau:'],
    },
    { type: 'field', field: 'quan_diem', indent: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Tôi cam kết không khiếu nại về việc Tòa án xét xử vắng mặt và đề nghị Quý Tòa tống đạt bản án/quyết định cho tôi theo địa chỉ nêu trên.'],
    },
    { type: 'signatures', parties: [{ title: 'Người làm đơn', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }] },
  ],
  aiSuggestions: [
    'Tôi đang công tác dài ngày ở nước ngoài nên không thể về dự phiên tòa ngày 20/12, tôi giữ nguyên toàn bộ yêu cầu đòi 90 triệu tiền nợ như đơn khởi kiện. Viết giúp phần lý do và quan điểm.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.ndn === 'string' && v.ndn.trim() ? `Đơn xin xét xử vắng mặt — ${v.ndn.trim()}` : undefined),
};
