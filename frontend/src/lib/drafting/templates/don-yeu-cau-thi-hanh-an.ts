import type { DraftTemplate } from '../types';
import { courtParty, placeDate } from './parts';

// Đơn yêu cầu thi hành án dân sự — căn cứ Điều 31 Luật Thi hành án dân sự 2008 (sửa đổi, bổ sung 2014).

const head = placeDate('chung');
const requester = courtParty({
  id: 'nyc',
  label: 'Người yêu cầu thi hành án',
  group: 'nguoi-yeu-cau',
  required: true,
  nameHint: 'Họ tên người được thi hành án hoặc người đại diện hợp pháp.',
  addressHint: 'Nơi cư trú hoặc địa chỉ trụ sở.',
});
const obligor = courtParty({
  id: 'npt',
  label: 'Người phải thi hành án',
  group: 'nguoi-phai-tha',
  required: true,
  nameHint: 'Họ tên cá nhân hoặc tên cơ quan, tổ chức phải thi hành án.',
  addressHint: 'Địa chỉ cư trú, trụ sở hoặc nơi có tài sản của người phải thi hành án.',
});

export const donYeuCauThiHanhAn: DraftTemplate = {
  id: 'don-yeu-cau-thi-hanh-an',
  version: 1,
  title: 'Đơn yêu cầu thi hành án dân sự',
  category: 'Việc dân sự & Thi hành án',
  description: 'Yêu cầu Cơ quan Thi hành án dân sự tổ chức thi hành bản án, quyết định đã có hiệu lực pháp luật.',
  source: { kind: 'reference', basis: 'Điều 31 Luật Thi hành án dân sự' },
  groups: [
    { id: 'chung', label: 'Cơ quan THA & bản án' },
    { id: 'nguoi-yeu-cau', label: 'Người yêu cầu' },
    { id: 'nguoi-phai-tha', label: 'Người phải thi hành án' },
    { id: 'noi-dung', label: 'Nội dung & tài sản' },
    { id: 'ky-ten', label: 'Tài liệu & ký tên' },
  ],
  fields: [
    ...head.fields,
    {
      id: 'co_quan_tha',
      label: 'Cơ quan Thi hành án dân sự nhận đơn',
      kind: 'text',
      group: 'chung',
      required: true,
      blank: 42,
      placeholder: 'Phòng Thi hành án dân sự khu vực 1 - Hà Nội',
      hint: 'Cơ quan thi hành án dân sự nơi Tòa án đã xét xử sơ thẩm.',
    },
    {
      id: 'ban_an',
      label: 'Bản án / Quyết định đề nghị thi hành',
      kind: 'text',
      group: 'chung',
      required: true,
      blank: 46,
      placeholder: 'Bản án dân sự số …/2026/DS-ST ngày … của Tòa án nhân dân …',
    },
    ...requester.fields,
    ...obligor.fields,
    {
      id: 'khoan_yeu_cau',
      label: 'Các khoản yêu cầu thi hành án',
      kind: 'list',
      group: 'noi-dung',
      required: true,
      blank: 2,
      placeholder: 'Buộc ông/bà … phải trả số tiền … đồng và tiền lãi chậm thi hành án',
      hint: 'Ghi rõ từng nghĩa vụ theo phần quyết định của bản án (khoản tiền, tài sản, nghĩa vụ giao nhà/đất…). Thời hiệu yêu cầu THA là 05 năm (Điều 30 Luật THADS).',
    },
    {
      id: 'tai_san_xac_minh',
      label: 'Thông tin về tài sản, điều kiện thi hành án (nếu biết)',
      kind: 'textarea',
      group: 'noi-dung',
      blank: 3,
      hint: 'Ghi địa chỉ nhà đất, số tài khoản ngân hàng, nơi làm việc hoặc thu nhập của người phải thi hành án (nếu biết).',
    },
    {
      id: 'tai_lieu',
      label: 'Tài liệu kèm theo',
      kind: 'list',
      group: 'ky-ten',
      required: true,
      blank: 2,
      placeholder: 'Bản án/Quyết định có hiệu lực pháp luật; bản sao CCCD…',
    },
    { id: 'nguoi_ky', label: 'Họ tên người ký', kind: 'text', group: 'ky-ten', required: true, blank: 22 },
  ],
  blocks: [
    { type: 'motto' },
    ...head.blocks,
    { type: 'title', text: 'ĐƠN YÊU CẦU THI HÀNH ÁN DÂN SỰ' },
    { type: 'para', align: 'center', runs: [{ text: 'Kính gửi: ', bold: true }, { field: 'co_quan_tha' }] },
    ...requester.blocks,
    ...obligor.blocks,
    {
      type: 'para',
      indent: true,
      gap: true,
      align: 'justify',
      runs: ['Căn cứ Điều 31 Luật Thi hành án dân sự, tôi làm đơn này đề nghị Quý cơ quan tổ chức thi hành ', { field: 'ban_an', bold: true }, ' đối với các khoản sau:'],
    },
    { type: 'field', field: 'khoan_yeu_cau', indent: true },
    { type: 'para', indent: true, gap: true, omitIfEmpty: ['tai_san_xac_minh'], runs: ['Thông tin về tài sản, điều kiện thi hành án của người phải thi hành án (nếu có):'] },
    { type: 'field', field: 'tai_san_xac_minh', indent: true, omitIfEmpty: true },
    { type: 'para', indent: true, gap: true, runs: ['Tài liệu gửi kèm theo đơn gồm có:'] },
    { type: 'field', field: 'tai_lieu', indent: true },
    { type: 'signatures', parties: [{ title: 'Người yêu cầu thi hành án', caption: '(Ký, ghi rõ họ tên)', nameField: 'nguoi_ky' }] },
  ],
  aiSuggestions: [
    'Bản án có hiệu lực từ tháng 10/2026 buộc ông Lê Văn C trả tôi 300 triệu nhưng ông C vẫn không trả. Điền giúp các khoản yêu cầu thi hành án.',
    'Còn thiếu mục bắt buộc nào chưa điền?',
  ],
  draftTitle: (v) => (typeof v.nyc === 'string' && v.nyc.trim() ? `Đơn thi hành án — ${v.nyc.trim()}` : undefined),
};
