import type { DraftTemplate } from '../types';
import { placeDate } from './parts';

// Phôi trắng tự soạn thảo — giữ sẵn Quốc hiệu, Tiêu ngữ, ngày tháng và chữ ký chuẩn văn bản hành chính/pháp lý.
// Phần thân bên trong do người dùng tự viết hoặc nhờ Gemini thiết kế & chỉnh sửa trực tiếp.

const head = placeDate('dau-trang');

export const tuSoanThao: DraftTemplate = {
  id: 'tu-soan-thao',
  version: 1,
  isCustomBlank: true,
  title: 'Văn bản tự soạn thảo',
  category: 'Tự soạn thảo',
  description: 'Phôi trắng chuẩn Quốc hiệu – Tiêu ngữ Việt Nam để tự soạn bố cục riêng hoặc nhờ Gemini thiết kế toàn bộ nội dung.',
  source: { kind: 'reference', basis: 'Nghị định 30/2020/NĐ-CP về công tác văn thư' },
  groups: [
    { id: 'dau-trang', label: 'Quốc hiệu & Tiêu đề' },
    { id: 'chu-the', label: 'Kính gửi & Mở đầu' },
    { id: 'noi-dung', label: 'Nội dung văn bản' },
    { id: 'ket-thuc', label: 'Đề nghị & Ký tên' },
  ],
  fields: [
    ...head.fields,
    {
      id: 'ten_van_ban',
      label: 'Tên văn bản',
      kind: 'text',
      group: 'dau-trang',
      required: true,
      blank: 36,
      placeholder: 'TÊN VĂN BẢN / ĐƠN / HỢP ĐỒNG…',
      hint: 'Nhập tên loại văn bản viết hoa (vd: ĐƠN XIN NGHỈ PHÉP, HỢP ĐỒNG DỊCH VỤ, BIÊN BẢN THỎA THUẬN…).',
    },
    {
      id: 'kinh_gui',
      label: 'Kính gửi (nếu có)',
      kind: 'textarea',
      group: 'chu-the',
      blank: 2,
      placeholder: 'Cơ quan, tổ chức hoặc cá nhân nhận (mỗi cơ quan 1 dòng)…',
      hint: 'Nhập mỗi cơ quan/người nhận trên một dòng (nhấn Enter để xuống dòng). Bỏ trống nếu là hợp đồng, biên bản hoặc văn bản không cần mục Kính gửi.',
    },
    {
      id: 'phan_mo_dau',
      label: 'Phần mở đầu / Thông tin các bên',
      kind: 'textarea',
      group: 'chu-the',
      blank: 3,
      placeholder: 'Tôi tên là… / Hôm nay, ngày… chúng tôi gồm: Bên A… Bên B…',
      hint: 'Thông tin người làm đơn, các bên giao kết hoặc căn cứ pháp lý mở đầu.',
    },
    {
      id: 'noi_dung_chinh',
      label: 'Nội dung chính',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 8,
      placeholder: 'Trình bày nội dung, điều khoản, thỏa thuận hoặc sự việc chi tiết tại đây…',
      hint: 'Bạn có thể tự gõ hoặc mô tả yêu cầu cho Gemini để AI dựng toàn bộ bố cục điều khoản.',
    },
    {
      id: 'de_nghi_ket_luan',
      label: 'Đề nghị / Cam kết / Hiệu lực',
      kind: 'textarea',
      group: 'ket-thuc',
      blank: 3,
      placeholder: 'Kính mong xem xét giải quyết… / Hai bên cam kết thực hiện đúng thỏa thuận…',
    },
    {
      id: 'tai_lieu',
      label: 'Tài liệu kèm theo (nếu có)',
      kind: 'list',
      group: 'ket-thuc',
      blank: 2,
      placeholder: 'Bản sao CCCD / Hợp đồng gốc / Chứng từ liên quan…',
    },
    {
      id: 'nguoi_ky',
      label: 'Họ tên người lập / ký văn bản',
      kind: 'text',
      group: 'ket-thuc',
      blank: 24,
    },
  ],
  blocks: [
    { type: 'motto' },
    ...head.blocks,
    {
      type: 'para',
      align: 'center',
      bold: true,
      gap: true,
      runs: [{ field: 'ten_van_ban', bold: true }],
    },
    {
      type: 'field',
      field: 'kinh_gui',
      omitIfEmpty: true,
      prefix: 'Kính gửi:',
      insetMm: 22,
    },
    { type: 'field', field: 'phan_mo_dau', indent: true, omitIfEmpty: true },
    { type: 'field', field: 'noi_dung_chinh', indent: true },
    { type: 'field', field: 'de_nghi_ket_luan', indent: true, omitIfEmpty: true },
    { type: 'para', indent: true, gap: true, omitIfEmpty: ['tai_lieu'], runs: ['Tài liệu kèm theo:'] },
    { type: 'field', field: 'tai_lieu', indent: true, omitIfEmpty: true },
    {
      type: 'signatures',
      parties: [{ title: 'Người lập văn bản', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }],
    },
  ],
  aiSuggestions: [
    'Soạn giúp tôi một mẫu Biên bản thỏa thuận bồi thường thiệt hại ngoài hợp đồng với bố cục đầy đủ.',
    'Soạn giúp tôi Đơn đề nghị xác nhận tình trạng pháp lý gửi UBND phường.',
    'Thiết kế bố cục Hợp đồng cung cấp dịch vụ ngắn gọn gồm: Thông tin hai bên, Phạm vi công việc, Thanh toán và Cam kết.',
  ],
  draftTitle: (v) =>
    typeof v.ten_van_ban === 'string' && v.ten_van_ban.trim() ? v.ten_van_ban.trim() : undefined,
};
