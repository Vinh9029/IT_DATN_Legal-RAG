import type { DraftTemplate } from '../types';
import { join, personParty, signedAt } from './parts';

// Hợp đồng vay tài sản (vay tiền) — căn cứ Điều 463–470 Bộ luật Dân sự 2015.

const opening = signedAt('chung');
const parties = join(
  personParty({ id: 'a', heading: 'BÊN CHO VAY (sau đây gọi là Bên A)', group: 'ben-a', role: 'Bên A', withPhone: true }),
  personParty({ id: 'b', heading: 'BÊN VAY (sau đây gọi là Bên B)', group: 'ben-b', role: 'Bên B', withPhone: true }),
);

export const hopDongVayTien: DraftTemplate = {
  id: 'hop-dong-vay-tien',
  version: 1,
  title: 'Hợp đồng vay tiền',
  category: 'Giao dịch dân sự',
  description: 'Thỏa thuận cho vay tiền mặt/chuyển khoản giữa cá nhân với nhau, ghi rõ thời hạn trả nợ và lãi suất theo Điều 468 BLDS 2015.',
  source: { kind: 'reference', basis: 'Điều 463–470 Bộ luật Dân sự 2015' },
  groups: [
    { id: 'chung', label: 'Thời gian & địa điểm' },
    { id: 'ben-a', label: 'Bên cho vay' },
    { id: 'ben-b', label: 'Bên vay' },
    { id: 'khoan-vay', label: 'Số tiền, lãi suất & thời hạn' },
    { id: 'dieu-khoan', label: 'Điều khoản khác' },
  ],
  fields: [
    { id: 'so_hop_dong', label: 'Số hợp đồng', kind: 'text', group: 'chung', blank: 6, placeholder: '01' },
    ...opening.fields,
    ...parties.fields,
    { id: 'so_tien', label: 'Số tiền vay', kind: 'money', group: 'khoan-vay', required: true, blank: 14, hint: 'Ghi bằng số; phần bằng chữ được tự động quy đổi.' },
    { id: 'muc_dich_vay', label: 'Mục đích vay', kind: 'text', group: 'khoan-vay', blank: 38, placeholder: 'phục vụ nhu cầu tiêu dùng / kinh doanh hợp pháp' },
    { id: 'tu_ngay', label: 'Ngày giải ngân', kind: 'date', group: 'khoan-vay', required: true },
    { id: 'den_ngay', label: 'Ngày đến hạn trả nợ', kind: 'date', group: 'khoan-vay', required: true },
    {
      id: 'lai_suat',
      label: 'Lãi suất thỏa thuận',
      kind: 'text',
      group: 'khoan-vay',
      required: true,
      blank: 24,
      placeholder: '0%/năm (không lãi) hoặc 10%/năm',
      hint: 'Theo khoản 1 Điều 468 BLDS 2015, lãi suất thỏa thuận không được vượt quá 20%/năm của khoản tiền vay.',
    },
    {
      id: 'phuong_thuc',
      label: 'Phương thức giao nhận & hoàn trả',
      kind: 'text',
      group: 'khoan-vay',
      required: true,
      blank: 36,
      placeholder: 'chuyển khoản vào số tài khoản … của Bên B',
    },
    { id: 'thoa_thuan_khac', label: 'Thỏa thuận khác (tài sản bảo đảm, phạt chậm trả…)', kind: 'textarea', group: 'dieu-khoan', blank: 2 },
    { id: 'so_ban', label: 'Số bản', kind: 'text', group: 'dieu-khoan', required: true, blank: 4, placeholder: '02' },
  ],
  blocks: [
    { type: 'motto' },
    { type: 'title', text: 'HỢP ĐỒNG VAY TIỀN', sub: ['Số: ', { field: 'so_hop_dong' }, '/HĐVT'] },
    { type: 'para', indent: true, italic: true, runs: ['- Căn cứ Bộ luật Dân sự số 91/2015/QH13 ngày 24 tháng 11 năm 2015;'] },
    ...opening.blocks,
    ...parties.blocks,
    { type: 'para', bold: true, gap: true, runs: ['Điều 1. Số tiền và mục đích vay'] },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['1. Bên A cho Bên B vay số tiền: ', { field: 'so_tien', bold: true }, ' đồng (Bằng chữ: ', { derived: 'money-words', from: 'so_tien' }, ').'],
    },
    { type: 'para', indent: true, omitIfEmpty: ['muc_dich_vay'], runs: ['2. Mục đích vay: ', { field: 'muc_dich_vay' }, '.'] },
    { type: 'para', bold: true, gap: true, runs: ['Điều 2. Thời hạn vay và lãi suất'] },
    { type: 'para', indent: true, runs: ['1. Thời hạn vay: Kể từ ', { field: 'tu_ngay' }, ' đến hết ', { field: 'den_ngay' }, '.'] },
    { type: 'para', indent: true, runs: ['2. Lãi suất vay: ', { field: 'lai_suat' }, ' (phù hợp Điều 468 Bộ luật Dân sự 2015).'] },
    { type: 'para', bold: true, gap: true, runs: ['Điều 3. Phương thức giao nhận tiền và nghĩa vụ trả nợ'] },
    { type: 'para', indent: true, align: 'justify', runs: ['1. Phương thức giao nhận tiền: ', { field: 'phuong_thuc' }, '.'] },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['2. Khi đến hạn trả nợ, Bên B phải hoàn trả đủ tiền gốc và lãi (nếu có) cho Bên A. Trường hợp chậm trả, Bên B phải chịu lãi chậm trả theo quy định tại khoản 5 Điều 466 Bộ luật Dân sự 2015.'],
    },
    { type: 'para', bold: true, gap: true, omitIfEmpty: ['thoa_thuan_khac'], runs: ['Điều 4. Thỏa thuận khác'] },
    { type: 'field', field: 'thoa_thuan_khac', indent: true, omitIfEmpty: true },
    { type: 'para', bold: true, gap: true, runs: ['Điều 5. Điều khoản chung'] },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['Hợp đồng có hiệu lực kể từ ngày ký và được lập thành ', { field: 'so_ban' }, ' bản có giá trị pháp lý như nhau, mỗi bên giữ một bản.'],
    },
    {
      type: 'signatures',
      parties: [
        { title: 'BÊN CHO VAY', caption: '(Ký, ghi rõ họ tên)', nameField: 'a_ho_ten' },
        { title: 'BÊN VAY', caption: '(Ký, ghi rõ họ tên)', nameField: 'b_ho_ten' },
      ],
    },
  ],
  aiSuggestions: [
    'Tôi cho chị Nguyễn Thị Hoa vay 150 triệu đồng trong 6 tháng, lãi suất 8%/năm, chuyển khoản qua ngân hàng. Điền giúp các điều khoản khoản vay.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.b_ho_ten === 'string' && v.b_ho_ten.trim() ? `Hợp đồng vay tiền — ${v.b_ho_ten.trim()}` : undefined),
};
