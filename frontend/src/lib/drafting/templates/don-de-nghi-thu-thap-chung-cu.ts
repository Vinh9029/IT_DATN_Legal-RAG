import type { DraftTemplate } from '../types';
import { courtParty, placeDate } from './parts';

// Đơn đề nghị Tòa án thu thập tài liệu, chứng cứ — căn cứ Điều 106 Bộ luật Tố tụng dân sự 2015.

const head = placeDate('chung');
const requester = courtParty({
  id: 'ndn',
  label: 'Người làm đơn',
  group: 'nguoi-don',
  required: true,
  nameHint: 'Họ tên đương sự hoặc người đại diện hợp pháp.',
  addressHint: 'Nơi cư trú hoặc trụ sở.',
});

export const donDeNghiThuThapChungCu: DraftTemplate = {
  id: 'don-de-nghi-thu-thap-chung-cu',
  version: 1,
  title: 'Đơn đề nghị thu thập chứng cứ',
  category: 'Tố tụng dân sự',
  description: 'Đề nghị Tòa án hỗ trợ thu thập tài liệu, chứng cứ từ cơ quan, tổ chức khi đương sự đã áp dụng mọi biện pháp nhưng không thu thập được.',
  source: { kind: 'reference', basis: 'Điều 106 Bộ luật Tố tụng dân sự 2015' },
  groups: [
    { id: 'chung', label: 'Tòa án & vụ án' },
    { id: 'nguoi-don', label: 'Người làm đơn' },
    { id: 'noi-dung', label: 'Chứng cứ cần thu thập' },
    { id: 'ky-ten', label: 'Tài liệu & ký tên' },
  ],
  fields: [
    ...head.fields,
    { id: 'toa_an', label: 'Tòa án giải quyết', kind: 'text', group: 'chung', required: true, blank: 40, placeholder: 'khu vực 1 - Hà Nội' },
    { id: 'vu_an', label: 'Tên vụ án & số thụ lý', kind: 'text', group: 'chung', required: true, blank: 44, placeholder: 'Tranh chấp quyền sử dụng đất — Thụ lý số …' },
    { id: 'tu_cach', label: 'Tư cách tố tụng', kind: 'text', group: 'nguoi-don', required: true, blank: 32, placeholder: 'Nguyên đơn / Bị đơn' },
    ...requester.fields,
    {
      id: 'chung_cu_can_thu_thap',
      label: 'Tài liệu, chứng cứ đề nghị Tòa án thu thập',
      kind: 'list',
      group: 'noi-dung',
      required: true,
      blank: 2,
      placeholder: 'Hồ sơ địa chính, trích lục biến động thửa đất số …',
    },
    {
      id: 'co_quan_luu_giu',
      label: 'Cơ quan, tổ chức, cá nhân đang lưu giữ',
      kind: 'text',
      group: 'noi-dung',
      required: true,
      blank: 44,
      placeholder: 'Văn phòng đăng ký đất đai / Ngân hàng TMCP …',
    },
    {
      id: 'ly_do',
      label: 'Vấn đề cần chứng minh & lý do không tự thu thập được',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      hint: 'Nêu rõ chứng cứ dùng để chứng minh điều gì và đương sự đã yêu cầu nhưng bị từ chối hoặc không thuộc thẩm quyền cung cấp.',
    },
    {
      id: 'tai_lieu',
      label: 'Văn bản chứng minh đã tự liên hệ (nếu có)',
      kind: 'list',
      group: 'ky-ten',
      blank: 2,
      placeholder: 'Văn bản từ chối cung cấp thông tin của …',
    },
    { id: 'nguoi_ky', label: 'Họ tên người ký', kind: 'text', group: 'ky-ten', required: true, blank: 22 },
  ],
  blocks: [
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN ĐỀ NGHỊ TÒA ÁN THU THẬP CHỨNG CỨ' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, 'Tòa án nhân dân ', { field: 'toa_an' }] },
    ...requester.blocks,
    { type: 'para', indent: true, runs: ['Là ', { field: 'tu_cach' }, ' trong vụ án: ', { field: 'vu_an' }, '.'] },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Căn cứ Điều 106 Bộ luật Tố tụng dân sự 2015, tôi làm đơn này kính đề nghị Tòa án tiến hành thu thập tài liệu, chứng cứ sau đây tại ', { field: 'co_quan_luu_giu', bold: true }, ':'],
    },
    { type: 'field', field: 'chung_cu_can_thu_thap', indent: true },
    { type: 'para', indent: true, gap: true, runs: ['Vấn đề cần chứng minh và lý do tôi không tự thu thập được:'] },
    { type: 'field', field: 'ly_do', indent: true },
    { type: 'para', indent: true, gap: true, omitIfEmpty: ['tai_lieu'], runs: ['Tài liệu kèm theo (chứng minh đã yêu cầu nhưng không được cung cấp):'] },
    { type: 'field', field: 'tai_lieu', indent: true, omitIfEmpty: true },
    { type: 'signatures', parties: [{ title: 'Người làm đơn', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }] },
  ],
  aiSuggestions: [
    'Ngân hàng từ chối cung cấp sao kê tài khoản của bị đơn vì lý do bảo mật thông tin khách hàng. Viết giúp đơn đề nghị Tòa án thu thập chứng cứ.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.ndn === 'string' && v.ndn.trim() ? `Đơn thu thập chứng cứ — ${v.ndn.trim()}` : undefined),
};
