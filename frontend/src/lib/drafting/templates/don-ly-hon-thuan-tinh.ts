import type { DraftTemplate } from '../types';
import { join, personParty, placeDate } from './parts';

// Mẫu số 01-VDS — Đơn yêu cầu công nhận thuận tình ly hôn, thỏa thuận nuôi con, chia tài sản khi ly hôn (NQ 04/2018/NQ-HĐTP; Điều 55 Luật HNGĐ 2014).

const head = placeDate('chung');
const spouses = join(
  personParty({ id: 'vo', heading: 'I. BÊN VỢ', group: 'ben-vo', role: 'Vợ', withPhone: true }),
  personParty({ id: 'chong', heading: 'II. BÊN CHỒNG', group: 'ben-chong', role: 'Chồng', withPhone: true }),
);

export const donLyHonThuanTinh: DraftTemplate = {
  id: 'don-ly-hon-thuan-tinh',
  version: 1,
  title: 'Đơn yêu cầu thuận tình ly hôn',
  category: 'Việc dân sự & Thi hành án',
  description: 'Hai vợ chồng cùng ký yêu cầu Tòa án công nhận thuận tình ly hôn, thỏa thuận nuôi con và chia tài sản (Mẫu số 01-VDS).',
  source: { kind: 'official', code: 'Mẫu số 01-VDS', issuedBy: 'Nghị quyết số 04/2018/NQ-HĐTP' },
  groups: [
    { id: 'chung', label: 'Tòa án & ngày làm đơn' },
    { id: 'ben-vo', label: 'Thông tin người vợ' },
    { id: 'ben-chong', label: 'Thông tin người chồng' },
    { id: 'noi-dung', label: 'Thỏa thuận ly hôn, con & tài sản' },
    { id: 'ky-ten', label: 'Tài liệu & chữ ký hai bên' },
  ],
  fields: [
    ...head.fields,
    { id: 'toa_an', label: 'Tòa án nhân dân nhận đơn', kind: 'text', group: 'chung', required: true, blank: 40, placeholder: 'khu vực 1 - Hà Nội' },
    ...spouses.fields,
    {
      id: 'thong_tin_ket_hon',
      label: 'Thông tin đăng ký kết hôn & lý do ly hôn',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      placeholder: 'Kết hôn ngày … theo Giấy chứng nhận kết hôn số … tại UBND … Quá trình chung sống phát sinh mâu thuẫn…',
      hint: 'Ghi ngày đăng ký kết hôn, nơi đăng ký và trình bày ngắn gọn tình trạng hôn nhân.',
    },
    {
      id: 'thoa_thuan_con_chung',
      label: 'Thỏa thuận về con chung',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      placeholder: 'Hai bên có 01 con chung là …; thỏa thuận giao con cho … trực tiếp nuôi dưỡng, cấp dưỡng …',
      hint: 'Ghi rõ tên, ngày sinh các con chung, người trực tiếp nuôi dưỡng và mức cấp dưỡng (hoặc ghi "Chưa có con chung").',
    },
    {
      id: 'thoa_thuan_tai_san',
      label: 'Thỏa thuận về tài sản chung & nợ chung',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      placeholder: 'Tự thỏa thuận phân chia / Không có tài sản chung, không yêu cầu Tòa án giải quyết…',
    },
    {
      id: 'tai_lieu',
      label: 'Tài liệu kèm theo đơn',
      kind: 'list',
      group: 'ky-ten',
      required: true,
      blank: 3,
      placeholder: 'Bản chính Giấy chứng nhận kết hôn; bản sao CCCD hai bên; bản sao Giấy khai sinh con…',
    },
  ],
  blocks: [
    { type: 'form-code', lines: ['Mẫu số 01-VDS (Ban hành kèm theo Nghị quyết số 04/2018/NQ-HĐTP', 'ngày 09 tháng 8 năm 2018 của Hội đồng Thẩm phán Tòa án nhân dân tối cao)'] },
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN YÊU CẦU CÔNG NHẬN THUẬN TÌNH LY HÔN, THỎA THUẬN NUÔI CON, CHIA TÀI SẢN KHI LY HÔN' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, 'Tòa án nhân dân ', { field: 'toa_an' }] },
    ...spouses.blocks,
    { type: 'para', bold: true, gap: true, runs: ['III. NỘI DUNG YÊU CẦU TÒA ÁN GIẢI QUYẾT'] },
    { type: 'para', indent: true, runs: ['1. Về quan hệ hôn nhân:'] },
    { type: 'field', field: 'thong_tin_ket_hon', indent: true },
    { type: 'para', indent: true, gap: true, runs: ['2. Về con chung:'] },
    { type: 'field', field: 'thoa_thuan_con_chung', indent: true },
    { type: 'para', indent: true, gap: true, runs: ['3. Về tài sản chung và nợ chung:'] },
    { type: 'field', field: 'thoa_thuan_tai_san', indent: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Hai chúng tôi cam đoan những nội dung thỏa thuận trên là hoàn toàn tự nguyện, không bị lừa dối hay ép buộc và đề nghị Tòa án công nhận thuận tình ly hôn theo Điều 55 Luật Hôn nhân và gia đình.'],
    },
    { type: 'para', indent: true, gap: true, runs: ['Danh mục tài liệu kèm theo đơn gồm có:'] },
    { type: 'field', field: 'tai_lieu', indent: true },
    {
      type: 'signatures',
      parties: [
        { title: 'NGƯỜI VỢ', caption: '(Ký, ghi rõ họ tên)', nameField: 'vo_ho_ten' },
        { title: 'NGƯỜI CHỒNG', caption: '(Ký, ghi rõ họ tên)', nameField: 'chong_ho_ten' },
      ],
    },
  ],
  aiSuggestions: [
    'Chúng tôi kết hôn năm 2020 tại UBND phường Dịch Vọng, chưa có con chung, không có tài sản hay nợ chung. Viết giúp phần nội dung thỏa thuận.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => {
    const a = typeof v.vo_ho_ten === 'string' ? v.vo_ho_ten.trim() : '';
    const b = typeof v.chong_ho_ten === 'string' ? v.chong_ho_ten.trim() : '';
    if (a && b) return `Thuận tình ly hôn — ${a} & ${b}`;
    return a || b ? `Thuận tình ly hôn — ${a || b}` : undefined;
  },
};
