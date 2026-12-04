import type { DraftTemplate } from '../types';
import { courtParty, placeDate } from './parts';

// Mẫu số 01-DS — Đơn yêu cầu áp dụng biện pháp khẩn cấp tạm thời (NQ 02/2020/NQ-HĐTP; Điều 111–133 BLTTDS 2015).

const head = placeDate('chung');
const requester = courtParty({
  id: 'nyc',
  label: 'Người yêu cầu',
  group: 'nguoi-yeu-cau',
  required: true,
  nameHint: 'Họ tên cá nhân hoặc tên cơ quan, tổ chức yêu cầu áp dụng biện pháp khẩn cấp tạm thời.',
  addressHint: 'Nơi cư trú hoặc trụ sở chính.',
});

export const donYeuCauApDungBpkctt: DraftTemplate = {
  id: 'don-yeu-cau-ap-dung-bpkctt',
  version: 1,
  title: 'Đơn yêu cầu áp dụng biện pháp khẩn cấp tạm thời',
  category: 'Tố tụng dân sự',
  description: 'Đề nghị Tòa án phong tỏa tài khoản, kê biên hoặc cấm chuyển dịch tài sản đang tranh chấp (Mẫu số 01-DS).',
  source: { kind: 'official', code: 'Mẫu số 01-DS', issuedBy: 'Nghị quyết số 02/2020/NQ-HĐTP' },
  groups: [
    { id: 'chung', label: 'Tòa án & vụ án' },
    { id: 'nguoi-yeu-cau', label: 'Người yêu cầu' },
    { id: 'noi-dung', label: 'Biện pháp & lý do áp dụng' },
    { id: 'ky-ten', label: 'Chứng cứ & ký tên' },
  ],
  fields: [
    ...head.fields,
    { id: 'toa_an', label: 'Tòa án nhận đơn', kind: 'text', group: 'chung', required: true, blank: 40, placeholder: 'khu vực 1 - Hà Nội' },
    { id: 'tu_cach', label: 'Tư cách tố tụng', kind: 'text', group: 'nguoi-yeu-cau', required: true, blank: 36, placeholder: 'Nguyên đơn trong vụ án tranh chấp…' },
    ...requester.fields,
    {
      id: 'nguoi_bi_ap_dung',
      label: 'Người bị yêu cầu áp dụng BPKCTT',
      kind: 'text',
      group: 'noi-dung',
      required: true,
      blank: 44,
      placeholder: 'Ông/Bà … (địa chỉ …)',
    },
    {
      id: 'bien_phap',
      label: 'Biện pháp khẩn cấp tạm thời yêu cầu áp dụng',
      kind: 'list',
      group: 'noi-dung',
      required: true,
      blank: 2,
      placeholder: 'Cấm chuyển dịch quyền về tài sản đối với thửa đất số …',
      hint: 'Nêu rõ biện pháp theo Điều 114 BLTTDS 2015: phong tỏa tài khoản, kê biên tài sản tranh chấp, cấm chuyển dịch quyền về tài sản…',
    },
    {
      id: 'ly_do',
      label: 'Lý do cần áp dụng BPKCTT',
      kind: 'textarea',
      group: 'noi-dung',
      required: true,
      blank: 4,
      hint: 'Chứng minh tính cấp bách: nếu không áp dụng ngay thì tài sản có nguy cơ bị tẩu tán, hủy hoại hoặc gây thiệt hại không thể khắc phục (Điều 111, 133 BLTTDS).',
    },
    {
      id: 'tai_lieu',
      label: 'Chứng cứ kèm theo',
      kind: 'list',
      group: 'ky-ten',
      required: true,
      blank: 2,
      placeholder: 'Giấy chứng nhận quyền sử dụng đất; thông tin giao dịch rao bán…',
    },
    { id: 'nguoi_ky', label: 'Họ tên người ký', kind: 'text', group: 'ky-ten', required: true, blank: 22 },
  ],
  blocks: [
    { type: 'form-code', lines: ['Mẫu số 01-DS (Ban hành kèm theo Nghị quyết số 02/2020/NQ-HĐTP', 'ngày 24 tháng 9 năm 2020 của Hội đồng Thẩm phán Tòa án nhân dân tối cao)'] },
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN YÊU CẦU ÁP DỤNG BIỆN PHÁP KHẨN CẤP TẠM THỜI' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, 'Tòa án nhân dân ', { field: 'toa_an' }] },
    ...requester.blocks,
    { type: 'para', indent: true, runs: ['Là: ', { field: 'tu_cach' }, '.'] },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Đề nghị Tòa án áp dụng biện pháp khẩn cấp tạm thời đối với: ', { field: 'nguoi_bi_ap_dung', bold: true }, '.'],
    },
    { type: 'para', indent: true, gap: true, runs: ['Biện pháp khẩn cấp tạm thời yêu cầu áp dụng:'] },
    { type: 'field', field: 'bien_phap', indent: true },
    { type: 'para', indent: true, gap: true, runs: ['Lý do cần phải áp dụng biện pháp khẩn cấp tạm thời:'] },
    { type: 'field', field: 'ly_do', indent: true },
    { type: 'para', indent: true, gap: true, runs: ['Tài liệu, chứng cứ gửi kèm theo đơn gồm có:'] },
    { type: 'field', field: 'tai_lieu', indent: true },
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Tôi cam đoan chịu trách nhiệm trước pháp luật về tính chính xác của yêu cầu và thực hiện biện pháp bảo đảm theo quy định tại Điều 136 Bộ luật Tố tụng dân sự 2015 (nếu thuộc trường hợp phải thực hiện).'],
    },
    { type: 'signatures', parties: [{ title: 'Người yêu cầu', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }] },
  ],
  aiSuggestions: [
    'Bị đơn đang rao bán căn nhà tranh chấp trên mạng dù Tòa án đã thụ lý vụ án. Soạn giúp phần biện pháp yêu cầu và lý do áp dụng.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.nyc === 'string' && v.nyc.trim() ? `Đơn yêu cầu BPKCTT — ${v.nyc.trim()}` : undefined),
};
