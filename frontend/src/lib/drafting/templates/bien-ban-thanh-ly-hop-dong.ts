import type { DraftTemplate } from '../types';
import { join, personParty, signedAt } from './parts';

// Biên bản thanh lý hợp đồng — căn cứ Điều 422 Bộ luật Dân sự 2015.

const opening = signedAt('chung');
const parties = join(
  personParty({ id: 'a', heading: 'BÊN A', group: 'ben-a', role: 'Bên A', withPhone: true }),
  personParty({ id: 'b', heading: 'BÊN B', group: 'ben-b', role: 'Bên B', withPhone: true }),
);

export const bienBanThanhLyHopDong: DraftTemplate = {
  id: 'bien-ban-thanh-ly-hop-dong',
  version: 1,
  title: 'Biên bản thanh lý hợp đồng',
  category: 'Giao dịch dân sự',
  description: 'Xác nhận hai bên đã hoàn thành nghĩa vụ, chốt công nợ/tiền cọc và chấm dứt hợp đồng dân sự.',
  source: { kind: 'reference', basis: 'Điều 422 Bộ luật Dân sự 2015' },
  groups: [
    { id: 'chung', label: 'Thời gian & hợp đồng gốc' },
    { id: 'ben-a', label: 'Bên A' },
    { id: 'ben-b', label: 'Bên B' },
    { id: 'noi-dung', label: 'Kết quả thực hiện & thanh toán' },
  ],
  fields: [
    ...opening.fields,
    {
      id: 'hop_dong_goc',
      label: 'Tên & số hợp đồng được thanh lý',
      kind: 'text',
      group: 'chung',
      required: true,
      blank: 44,
      placeholder: 'Hợp đồng đặt cọc / thuê nhà số 01 ký ngày …',
    },
    ...parties.fields,
    {
      id: 'ket_qua_thuc_hien',
      label: 'Kết quả thực hiện hợp đồng',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 3,
      placeholder: 'Hai bên đã hoàn thành đầy đủ nghĩa vụ bàn giao tài sản và thanh toán…',
    },
    {
      id: 'quyet_toan',
      label: 'Nghĩa vụ thanh toán / hoàn trả còn lại',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 2,
      placeholder: 'Bên A đã hoàn trả 100% tiền cọc là 20.000.000 đồng cho Bên B; hai bên không còn công nợ.',
    },
    { id: 'so_ban', label: 'Số bản', kind: 'text', group: 'noi-dung', required: true, blank: 4, placeholder: '02' },
  ],
  blocks: [
    { type: 'motto' },
    { type: 'title', text: 'BIÊN BẢN THANH LÝ HỢP ĐỒNG' },
    { type: 'para', indent: true, italic: true, runs: ['- Căn cứ Bộ luật Dân sự 2015;'] },
    { type: 'para', indent: true, italic: true, runs: ['- Căn cứ ', { field: 'hop_dong_goc' }, '.'] },
    ...opening.blocks,
    ...parties.blocks,
    { type: 'para', bold: true, gap: true, runs: ['I. KẾT QUẢ THỰC HIỆN HỢP ĐỒNG'] },
    { type: 'field', field: 'ket_qua_thuc_hien', indent: true },
    { type: 'para', bold: true, gap: true, runs: ['II. QUYẾT TOÁN NGHĨA VỤ CÒN LẠI'] },
    { type: 'field', field: 'quyet_toan', indent: true },
    { type: 'para', bold: true, gap: true, runs: ['III. CAM KẾT CHẤM DỨT HỢP ĐỒNG'] },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['Kể từ thời điểm ký Biên bản này, ', { field: 'hop_dong_goc' }, ' chính thức chấm dứt hiệu lực. Hai bên cam kết không khiếu nại, tranh chấp về sau đối với các nghĩa vụ đã thanh lý.'],
    },
    {
      type: 'para',
      indent: true,
      gap: true,
      runs: ['Biên bản được lập thành ', { field: 'so_ban' }, ' bản có giá trị pháp lý như nhau, mỗi bên giữ một bản.'],
    },
    {
      type: 'signatures',
      parties: [
        { title: 'ĐẠI DIỆN BÊN A', caption: '(Ký, ghi rõ họ tên)', nameField: 'a_ho_ten' },
        { title: 'ĐẠI DIỆN BÊN B', caption: '(Ký, ghi rõ họ tên)', nameField: 'b_ho_ten' },
      ],
    },
  ],
  aiSuggestions: [
    'Hai bên đồng ý thanh lý hợp đồng thuê nhà ký ngày 01/01/2026 trước hạn, chủ nhà đã trả lại 15 triệu tiền cọc và không còn nợ tiền điện nước. Viết giúp mục kết quả và quyết toán.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.hop_dong_goc === 'string' && v.hop_dong_goc.trim() ? `Thanh lý — ${v.hop_dong_goc.trim()}` : undefined),
};
