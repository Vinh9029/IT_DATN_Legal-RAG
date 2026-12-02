import type { DraftTemplate } from '../types';
import { ADDRESS_EXAMPLE, join, personParty, signedAt } from './parts';

// Hợp đồng thuê nhà ở — căn cứ Điều 472–482 Bộ luật Dân sự 2015 và Luật Nhà ở 2023.

const opening = signedAt('chung');
const parties = join(
  personParty({ id: 'a', heading: 'BÊN CHO THUÊ (sau đây gọi là Bên A)', group: 'ben-a', role: 'Bên A', withPhone: true }),
  personParty({ id: 'b', heading: 'BÊN THUÊ (sau đây gọi là Bên B)', group: 'ben-b', role: 'Bên B', withPhone: true }),
);

export const hopDongThueNha: DraftTemplate = {
  id: 'hop-dong-thue-nha',
  version: 1,
  title: 'Hợp đồng thuê nhà ở',
  category: 'Giao dịch dân sự',
  description: 'Thỏa thuận thuê nhà ở/căn hộ kèm giá thuê, tiền cọc, thời hạn và quyền chấm dứt hợp đồng trước hạn.',
  source: { kind: 'reference', basis: 'Điều 472–482 Bộ luật Dân sự 2015 & Luật Nhà ở 2023' },
  groups: [
    { id: 'chung', label: 'Thời gian & địa điểm' },
    { id: 'ben-a', label: 'Bên cho thuê' },
    { id: 'ben-b', label: 'Bên thuê' },
    { id: 'nha-thue', label: 'Thông tin nhà, giá & tiền cọc' },
    { id: 'dieu-khoan', label: 'Điều khoản khác' },
  ],
  fields: [
    { id: 'so_hop_dong', label: 'Số hợp đồng', kind: 'text', group: 'chung', blank: 6, placeholder: '01' },
    ...opening.fields,
    ...parties.fields,
    { id: 'dia_chi_nha', label: 'Địa chỉ nhà/căn hộ cho thuê', kind: 'text', group: 'nha-thue', required: true, blank: 48, placeholder: ADDRESS_EXAMPLE },
    { id: 'mo_ta_nha', label: 'Đặc điểm diện tích & trang thiết bị bàn giao', kind: 'textarea', group: 'nha-thue', blank: 2, placeholder: 'Diện tích 60m², gồm 02 phòng ngủ, điều hòa, bình nóng lạnh…' },
    { id: 'gia_thue', label: 'Giá thuê hàng tháng', kind: 'money', group: 'nha-thue', required: true, blank: 12 },
    { id: 'tien_coc', label: 'Tiền đặt cọc', kind: 'money', group: 'nha-thue', required: true, blank: 12 },
    { id: 'tu_ngay', label: 'Thời hạn thuê từ ngày', kind: 'date', group: 'nha-thue', required: true },
    { id: 'den_ngay', label: 'Đến hết ngày', kind: 'date', group: 'nha-thue', required: true },
    { id: 'thanh_toan', label: 'Kỳ hạn & hình thức thanh toán', kind: 'text', group: 'nha-thue', required: true, blank: 36, placeholder: 'thanh toán 01 tháng/lần vào ngày 05 hàng tháng' },
    { id: 'thoa_thuan_khac', label: 'Thỏa thuận khác (chi phí điện nước, báo trước…)', kind: 'textarea', group: 'dieu-khoan', blank: 2 },
    { id: 'so_ban', label: 'Số bản', kind: 'text', group: 'dieu-khoan', required: true, blank: 4, placeholder: '02' },
  ],
  blocks: [
    { type: 'motto' },
    { type: 'title', text: 'HỢP ĐỒNG THUÊ NHÀ Ở', sub: ['Số: ', { field: 'so_hop_dong' }, '/HĐTN'] },
    { type: 'para', indent: true, italic: true, runs: ['- Căn cứ Bộ luật Dân sự 2015 và Luật Nhà ở 2023;'] },
    ...opening.blocks,
    ...parties.blocks,
    { type: 'para', bold: true, gap: true, runs: ['Điều 1. Đối tượng hợp đồng'] },
    { type: 'para', indent: true, align: 'justify', runs: ['Bên A đồng ý cho Bên B thuê nhà ở tại địa chỉ: ', { field: 'dia_chi_nha', bold: true }, '.'] },
    { type: 'para', indent: true, omitIfEmpty: ['mo_ta_nha'], runs: ['Đặc điểm và trang thiết bị bàn giao:'] },
    { type: 'field', field: 'mo_ta_nha', indent: true, omitIfEmpty: true },
    { type: 'para', bold: true, gap: true, runs: ['Điều 2. Thời hạn, giá thuê và đặt cọc'] },
    { type: 'para', indent: true, runs: ['1. Thời hạn thuê: Kể từ ', { field: 'tu_ngay' }, ' đến hết ', { field: 'den_ngay' }, '.'] },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['2. Giá thuê: ', { field: 'gia_thue', bold: true }, ' đồng/tháng (Bằng chữ: ', { derived: 'money-words', from: 'gia_thue' }, '). Thanh toán: ', { field: 'thanh_toan' }, '.'],
    },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['3. Tiền đặt cọc: ', { field: 'tien_coc', bold: true }, ' đồng (Bằng chữ: ', { derived: 'money-words', from: 'tien_coc' }, '). Tiền cọc được hoàn trả khi chấm dứt hợp đồng nếu Bên B thực hiện đúng nghĩa vụ và không gây hư hỏng tài sản.'],
    },
    { type: 'para', bold: true, gap: true, runs: ['Điều 3. Quyền, nghĩa vụ các bên và chấm dứt hợp đồng'] },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['1. Bên A bảo đảm quyền sử dụng ổn định, hợp pháp cho Bên B trong suốt thời hạn thuê; Bên B sử dụng đúng mục đích, giữ gìn tài sản và thanh toán đầy đủ tiền thuê, điện nước.'],
    },
    {
      type: 'para',
      indent: true,
      align: 'justify',
      runs: ['2. Bên nào muốn đơn phương chấm dứt hợp đồng trước hạn phải thông báo bằng văn bản cho bên kia trước ít nhất 30 ngày, trừ trường hợp vi phạm nghiêm trọng nghĩa vụ hợp đồng.'],
    },
    { type: 'para', indent: true, omitIfEmpty: ['thoa_thuan_khac'], runs: ['3. Thỏa thuận khác:'] },
    { type: 'field', field: 'thoa_thuan_khac', indent: true, omitIfEmpty: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Hợp đồng được lập thành ', { field: 'so_ban' }, ' bản có giá trị pháp lý như nhau, mỗi bên giữ một bản.'],
    },
    {
      type: 'signatures',
      parties: [
        { title: 'BÊN CHO THUÊ', caption: '(Ký, ghi rõ họ tên)', nameField: 'a_ho_ten' },
        { title: 'BÊN THUÊ', caption: '(Ký, ghi rõ họ tên)', nameField: 'b_ho_ten' },
      ],
    },
  ],
  aiSuggestions: [
    'Tôi thuê căn hộ tại Cầu Giấy, Hà Nội giá 10 triệu/tháng, đặt cọc 10 triệu, thời hạn 1 năm từ 01/01/2027, trả tiền đầu mỗi tháng. Điền giúp các thông số thuê nhà.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.b_ho_ten === 'string' && v.b_ho_ten.trim() ? `Hợp đồng thuê nhà — ${v.b_ho_ten.trim()}` : undefined),
};
