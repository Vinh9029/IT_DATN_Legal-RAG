import type { DraftTemplate } from '../types';
import { courtParty, placeDate } from './parts';

// Đơn xin rút đơn khởi kiện — căn cứ điểm c khoản 1 Điều 217, Điều 218, Điều 244 BLTTDS 2015.

const head = placeDate('chung');
const plaintiff = courtParty({
  id: 'nkk',
  label: 'Người khởi kiện',
  group: 'nguoi-don',
  required: true,
  nameHint: 'Họ tên nguyên đơn hoặc người đại diện hợp pháp.',
  addressHint: 'Nơi cư trú hoặc trụ sở.',
});

export const donRutDonKhoiKien: DraftTemplate = {
  id: 'don-rut-don-khoi-kien',
  version: 1,
  title: 'Đơn xin rút đơn khởi kiện',
  category: 'Tố tụng dân sự',
  description: 'Rút toàn bộ hoặc một phần yêu cầu khởi kiện khi các bên đã tự thỏa thuận hoặc không tiếp tục khởi kiện.',
  source: { kind: 'reference', basis: 'Điều 217, Điều 218, Điều 244 Bộ luật Tố tụng dân sự 2015' },
  groups: [
    { id: 'chung', label: 'Tòa án & vụ án' },
    { id: 'nguoi-don', label: 'Người khởi kiện' },
    { id: 'noi-dung', label: 'Nội dung & lý do rút đơn' },
    { id: 'ky-ten', label: 'Ký tên' },
  ],
  fields: [
    ...head.fields,
    { id: 'toa_an', label: 'Tòa án nhận đơn', kind: 'text', group: 'chung', required: true, blank: 40, placeholder: 'khu vực 1 - Hà Nội' },
    { id: 'vu_an', label: 'Thông tin vụ án & bị đơn', kind: 'text', group: 'chung', required: true, blank: 46, placeholder: 'Tranh chấp hợp đồng vay tài sản với ông/bà …' },
    { id: 'so_thu_ly', label: 'Số thông báo thụ lý (nếu đã thụ lý)', kind: 'text', group: 'chung', blank: 28, placeholder: 'Số …/2026/TLST-DS ngày …' },
    ...plaintiff.fields,
    {
      id: 'pham_vi_rut',
      label: 'Phạm vi rút đơn',
      kind: 'text',
      group: 'noi-dung',
      required: true,
      blank: 40,
      placeholder: 'rút toàn bộ yêu cầu khởi kiện',
      hint: 'Ghi rõ rút toàn bộ đơn khởi kiện hay chỉ rút một phần yêu cầu.',
    },
    {
      id: 'ly_do',
      label: 'Lý do rút đơn khởi kiện',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      placeholder: 'Các bên đã tự thương lượng, bị đơn đã hoàn trả đầy đủ số tiền…',
    },
    { id: 'nguoi_ky', label: 'Họ tên người ký', kind: 'text', group: 'ky-ten', required: true, blank: 22 },
  ],
  blocks: [
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN XIN RÚT ĐƠN KHỞI KIỆN' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, 'Tòa án nhân dân ', { field: 'toa_an' }] },
    ...plaintiff.blocks,
    { type: 'para', indent: true, runs: ['Là nguyên đơn trong vụ án: ', { field: 'vu_an' }, '.'] },
    { type: 'para', indent: true, omitIfEmpty: ['so_thu_ly'], runs: ['Vụ án đã được thụ lý theo Thông báo số: ', { field: 'so_thu_ly' }, '.'] },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Nay, hoàn toàn tự nguyện và không bị ép buộc, tôi làm đơn này đề nghị Quý Tòa cho phép tôi ', { field: 'pham_vi_rut', bold: true }, ' với lý do:'],
    },
    { type: 'field', field: 'ly_do', indent: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Đề nghị Tòa án nhân dân ', { field: 'toa_an' }, ' đình chỉ giải quyết vụ án theo quy định tại Điều 217 Bộ luật Tố tụng dân sự 2015 và xử lý hoàn trả tiền tạm ứng án phí (nếu có) theo quy định pháp luật.'],
    },
    { type: 'signatures', parties: [{ title: 'Người khởi kiện', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }] },
  ],
  aiSuggestions: [
    'Bị đơn đã trả hết 200 triệu đồng cho tôi theo biên bản hòa giải ngày hôm qua nên tôi muốn rút toàn bộ đơn khởi kiện. Điền giúp tôi lý do và phạm vi rút đơn.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.nkk === 'string' && v.nkk.trim() ? `Đơn rút đơn khởi kiện — ${v.nkk.trim()}` : undefined),
};
