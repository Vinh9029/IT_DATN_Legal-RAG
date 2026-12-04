import type { DraftTemplate } from '../types';
import { courtParty, placeDate } from './parts';

// Đơn xin hoãn phiên tòa — căn cứ Điều 227, Điều 233 Bộ luật Tố tụng dân sự 2015.

const head = placeDate('chung');
const applicant = courtParty({
  id: 'ndn',
  label: 'Người làm đơn',
  group: 'nguoi-don',
  required: true,
  nameHint: 'Họ tên đương sự hoặc người đại diện hợp pháp.',
  addressHint: 'Địa chỉ cư trú hoặc trụ sở.',
});

export const donXinHoanPhienToa: DraftTemplate = {
  id: 'don-xin-hoan-phien-toa',
  version: 1,
  title: 'Đơn xin hoãn phiên tòa',
  category: 'Tố tụng dân sự',
  description: 'Đề nghị Hội đồng xét xử hoãn phiên tòa vì lý do chính đáng (ốm đau, sự kiện bất khả kháng, cần thu thập chứng cứ…).',
  source: { kind: 'reference', basis: 'Điều 227, Điều 233 Bộ luật Tố tụng dân sự 2015' },
  groups: [
    { id: 'chung', label: 'Tòa án & phiên tòa' },
    { id: 'nguoi-don', label: 'Người làm đơn' },
    { id: 'ly-do', label: 'Lý do & đề nghị' },
    { id: 'ky-ten', label: 'Tài liệu & ký tên' },
  ],
  fields: [
    ...head.fields,
    { id: 'toa_an', label: 'Tòa án nhận đơn', kind: 'text', group: 'chung', required: true, blank: 40, placeholder: 'khu vực 1 - Hà Nội' },
    { id: 'tu_cach', label: 'Tư cách tố tụng', kind: 'text', group: 'nguoi-don', required: true, blank: 36, placeholder: 'Nguyên đơn trong vụ án dân sự thụ lý số …' },
    ...applicant.fields,
    { id: 'ngay_mo_phien_toa', label: 'Ngày mở phiên tòa theo giấy triệu tập', kind: 'date', group: 'chung', required: true },
    {
      id: 'giay_trieu_tap',
      label: 'Số giấy triệu tập / Quyết định đưa vụ án ra xét xử',
      kind: 'text',
      group: 'chung',
      blank: 28,
      placeholder: 'Quyết định số …/2026/QĐXXST-DS',
    },
    {
      id: 'ly_do_hoan',
      label: 'Lý do xin hoãn phiên tòa',
      kind: 'textarea',
      group: 'ly-do',
      required: true,
      blank: 4,
      hint: 'Trình bày rõ lý do khách quan, bất khả kháng hoặc trở ngại khách quan khiến không thể tham gia phiên tòa (Điều 227 BLTTDS 2015).',
    },
    {
      id: 'tai_lieu',
      label: 'Tài liệu chứng minh kèm theo',
      kind: 'list',
      group: 'ky-ten',
      blank: 2,
      placeholder: 'Giấy xác nhận nhập viện / Vé công tác…',
    },
    { id: 'nguoi_ky', label: 'Họ tên người ký', kind: 'text', group: 'ky-ten', required: true, blank: 22 },
  ],
  blocks: [
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN XIN HOÃN PHIÊN TÒA' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, 'Tòa án nhân dân ', { field: 'toa_an' }] },
    ...applicant.blocks,
    { type: 'para', indent: true, runs: ['Là: ', { field: 'tu_cach' }, '.'] },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: [
        'Theo ',
        { field: 'giay_trieu_tap' },
        { text: 'Giấy triệu tập của Tòa án', whenEmpty: 'giay_trieu_tap' },
        ', phiên tòa xét xử vụ án nêu trên được mở vào ',
        { field: 'ngay_mo_phien_toa' },
        '.',
      ],
    },
    { type: 'para', indent: true, gap: true, runs: ['Tuy nhiên, tôi làm đơn này kính đề nghị Hội đồng xét xử xem xét hoãn phiên tòa vì lý do sau:'] },
    { type: 'field', field: 'ly_do_hoan', indent: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Kính mong Quý Tòa chấp thuận hoãn phiên tòa và thông báo lại lịch xét xử mới để tôi thực hiện đầy đủ quyền, nghĩa vụ tố tụng theo quy định của Bộ luật Tố tụng dân sự 2015.'],
    },
    { type: 'para', indent: true, gap: true, omitIfEmpty: ['tai_lieu'], runs: ['Tài liệu kèm theo:'] },
    { type: 'field', field: 'tai_lieu', indent: true, omitIfEmpty: true },
    { type: 'signatures', parties: [{ title: 'Người làm đơn', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }] },
  ],
  aiSuggestions: [
    'Tôi bị tai nạn phải điều trị nội trú tại bệnh viện từ ngày 02/12 đến 10/12 nên không thể dự phiên tòa ngày 05/12. Viết giúp lý do xin hoãn phiên tòa.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.ndn === 'string' && v.ndn.trim() ? `Đơn xin hoãn phiên tòa — ${v.ndn.trim()}` : undefined),
};
