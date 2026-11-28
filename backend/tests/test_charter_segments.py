"""租约可排航段测试：检索、租期筛选、保留/候补/撤销/签认与晚到相交冲突。

使用标准库 unittest 编写（pytest 也能直接收集），无需额外依赖。
"""
from __future__ import annotations

import unittest

from app.seed import SEED_ROWS
from app.services import charter_segment
from app.services.charter import CharterService
from app.services.charter_lease import (
    segment_credential_valid,
    segment_within_lease,
    validate_voyage_segment,
)
from app.services.charter_segment import (
    cancel_request,
    expire_segment,
    respond_cancel,
    search_segments,
    sign_request,
    submit_request,
)
from app.services.voyage import VoyageService
from app.store import store


class CharterSegmentTestBase(unittest.TestCase):
    """每个用例前还原航段与办理流水，避免用例间相互污染。"""

    def setUp(self) -> None:
        store._tables[charter_segment.SEGMENT_MODULE] = [
            dict(row) for row in SEED_ROWS[charter_segment.SEGMENT_MODULE]]
        store._tables[charter_segment.REQUEST_MODULE] = []


class TestLeaseSegmentTable(CharterSegmentTestBase):
    def test_contract_page_filters_legs_after_return_date(self):
        data = CharterService().lease_segments(4)
        self.assertTrue(data["ok"])
        self.assertTrue(all(item["可排期"] == "是" for item in data["items"]))
        # 预计返航晚于 12-21 12:00 的航段被筛掉
        self.assertEqual([item["id"] for item in data["filtered"]], [5])
        self.assertIn("筛掉", data["message"])

    def test_over_lease_segment_cannot_submit(self):
        result = submit_request(5, "保留", "丁航运")
        self.assertFalse(result["ok"])
        self.assertIn("超出租期", result["message"])

    def test_segment_within_lease_uses_lease_end_moment(self):
        ok, msg = segment_within_lease(store.find("charter_segment", 1))
        self.assertTrue(ok, msg)
        ok, msg = segment_within_lease(store.find("charter_segment", 5))
        self.assertFalse(ok)
        self.assertIn("退租", msg)


class TestSegmentSearch(CharterSegmentTestBase):
    def test_search_by_vessel_returns_occupancy(self):
        items, total = search_segments(vessel="远洋一号")
        self.assertEqual(total, 4)  # 超期航段默认排除
        statuses = {item["id"]: item["占用状态"] for item in items}
        self.assertEqual(statuses[4], "已签认")
        self.assertEqual(statuses[1], "可租")

    def test_search_by_voyage_matches_linked_segment(self):
        items, total = search_segments(voyage_id=4)
        self.assertGreaterEqual(total, 1)
        self.assertTrue(any(item["关联航次"] == 4 for item in items))
        self.assertEqual(items[0]["可租时段起"], "2026-12-19 08:00")

    def test_search_by_original_segment_filters(self):
        """原航段筛选项：按同一船同一日期段检索，核对还能办什么。"""
        items, _ = search_segments(
            vessel="远洋一号", date_from="2026-12-20 18:30",
            date_to="2026-12-21 10:00", applicant="乙航运")
        self.assertEqual({item["id"] for item in items}, {1, 2, 3})

    def test_search_by_segment_id(self):
        items, total = search_segments(segment_id=2)
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["id"], 2)


class TestReserveAndWaitlist(CharterSegmentTestBase):
    def test_first_reserve_gets_credential(self):
        result = submit_request(1, "保留", "甲航运")
        self.assertTrue(result["ok"])
        self.assertEqual(result["segment"]["占用状态"], "保留中")
        self.assertEqual(result["segment"]["可签认人"], "甲航运")
        self.assertEqual(result["segment"]["凭证是否有效"], "是")

    def test_other_party_goes_to_waitlist_on_overlapping_segment(self):
        submit_request(1, "保留", "甲航运")
        result = submit_request(2, "保留", "乙航运")
        self.assertTrue(result["ok"])
        self.assertEqual(result["request"]["status"], "候补中")
        # 候补方不能拿到凭证，也不能占相交船期
        self.assertEqual(store.find("charter_segment", 2)["占用状态"], "可租")
        self.assertEqual(result["request"]["可签认人"], "甲航运")

    def test_ticket_query_shows_holder_before_consuming(self):
        first = submit_request(1, "保留", "甲航运")
        queried = CharterService().query_ticket(first["待处理号"], "乙航运")
        self.assertTrue(queried["ok"])
        self.assertEqual(queried["item"]["可签认人"], "甲航运")
        self.assertEqual(queried["item"]["查询方能否签认"], "否")

    def test_waitlist_ticket_query_reports_original_result(self):
        submit_request(1, "保留", "甲航运")
        second = submit_request(2, "保留", "乙航运")
        queried = CharterService().query_ticket(second["待处理号"], "乙航运")
        self.assertEqual(queried["item"]["status"], "候补中")
        self.assertIn("候补", queried["item"]["办理结果"])


class TestCancelAndSuccession(CharterSegmentTestBase):
    def test_cancel_before_fulfil_keeps_credential_valid(self):
        first = submit_request(1, "保留", "甲航运")
        result = cancel_request(first["待处理号"], "甲航运")
        self.assertTrue(result["ok"])
        self.assertEqual(result["request"]["status"], "撤销处理中")
        self.assertEqual(result["segment"]["凭证是否有效"], "是")
        self.assertEqual(result["segment"]["可签认人"], "甲航运")

    def test_cancel_response_releases_and_promotes_waitlist(self):
        first = submit_request(1, "保留", "甲航运")
        second = submit_request(2, "保留", "乙航运")
        cancel_request(first["待处理号"], "甲航运")
        result = respond_cancel(first["待处理号"], approve=True)
        self.assertTrue(result["ok"])
        self.assertIn("乙航运", result["message"])
        # 候补在相交航段上也能接续，因为船是同一艘
        promoted = store.find("_charter_request", second["request"]["id"])
        self.assertEqual(promoted["status"], "待处理")
        self.assertEqual(promoted["可签认人"], "乙航运")
        self.assertEqual(store.find("charter_segment", 2)["申请方"], "乙航运")
        self.assertEqual(store.find("charter_segment", 2)["凭证状态"], "有效")

    def test_released_segment_without_waitlist_accepts_new_request(self):
        """撤销释放且无人候补时，航段回到可租，下一位申请人可再次领取凭证。"""
        first = submit_request(1, "保留", "甲航运")
        cancel_request(first["待处理号"], "甲航运")
        respond_cancel(first["待处理号"], approve=True)
        self.assertEqual(store.find("charter_segment", 1)["占用状态"], "可租")
        self.assertEqual(store.find("charter_segment", 1)["凭证状态"], "")
        again = submit_request(1, "保留", "丁航运")
        self.assertTrue(again["ok"])
        self.assertEqual(again["segment"]["可签认人"], "丁航运")

    def test_reissue_sign_request_from_original_result(self):
        submit_request(1, "保留", "甲航运")
        second = submit_request(2, "保留", "乙航运")
        cancel_request("REQ-20261220-0001", "甲航运")
        respond_cancel("REQ-20261220-0001", approve=True)
        reissued = submit_request(
            2, "签认", "乙航运", original_ticket=second["待处理号"])
        self.assertTrue(reissued["ok"])
        self.assertEqual(reissued["segment"]["可签认人"], "乙航运")
        self.assertEqual(reissued["request"]["原待处理号"], second["待处理号"])

    def test_late_signer_cannot_sign_when_cancel_response_pending(self):
        first = submit_request(1, "保留", "甲航运")
        third = submit_request(3, "签认", "丙航运")
        cancel_request(first["待处理号"], "甲航运")
        # 撤销回应还没到：甲仍可签认，丙不能
        ok, _ = segment_credential_valid(store.find("charter_segment", 1))
        self.assertTrue(ok)
        voyage, _ = VoyageService().create_entry({
            "船舶编号": 4, "航线编号": 3,
            "计划离港": "2026-12-20 21:00", "计划到港": "2026-12-21 06:00",
        })
        late = sign_request(third["待处理号"], "丙航运", voyage["id"])
        self.assertFalse(late["ok"])
        self.assertIn("凭证", late["message"])


class TestVoyageSigningByCredential(CharterSegmentTestBase):
    def test_sign_with_valid_credential_succeeds(self):
        submit_request(2, "保留", "乙航运")  # 无人占用，乙直接拿到凭证
        voyage, msg = VoyageService().create_entry({
            "船舶编号": 4, "航线编号": 3,
            "计划离港": "2026-12-20 21:00", "计划到港": "2026-12-21 06:00",
        })
        self.assertIsNotNone(voyage, msg)
        ticket = store.rows("_charter_request")[0]["待处理号"]
        result = sign_request(ticket, "乙航运", voyage["id"])
        self.assertTrue(result["ok"])
        self.assertEqual(store.find("charter_segment", 2)["占用状态"], "已签认")
        self.assertEqual(store.find("voyage", voyage["id"])["航段凭证"], "LEG-20261220-02")
        # 凭凭证签认即正式排期，航次状态同步为已签认
        self.assertEqual(store.find("voyage", voyage["id"])["status"], "已签认")

    def test_sign_requires_matching_vessel(self):
        submit_request(2, "保留", "乙航运")
        voyage, _ = VoyageService().create_entry({
            "船舶编号": 4, "航线编号": 3,
            "计划离港": "2026-12-20 21:00", "计划到港": "2026-12-21 06:00",
        })
        voyage["船舶编号"] = 3
        voyage["航段编号"] = 2
        ok, msg, _ = validate_voyage_segment(voyage)
        self.assertFalse(ok)
        self.assertIn("不一致", msg)

    def test_sign_requires_time_inside_segment(self):
        submit_request(2, "保留", "乙航运")
        voyage, _ = VoyageService().create_entry({
            "船舶编号": 4, "航线编号": 3,
            "计划离港": "2026-12-21 15:00", "计划到港": "2026-12-21 23:00",
        })
        ticket = store.rows("_charter_request")[0]["待处理号"]
        result = sign_request(ticket, "乙航运", voyage["id"])
        self.assertFalse(result["ok"])
        self.assertIn("不在航段", result["message"])

    def test_chartered_voyage_without_credential_fails(self):
        voyage, _ = VoyageService().create_entry({
            "船舶编号": 4, "航线编号": 3,
            "计划离港": "2026-12-20 21:00", "计划到港": "2026-12-21 06:00",
        })
        ok, msg, _ = validate_voyage_segment(voyage)
        self.assertFalse(ok)
        self.assertIn("未关联可租航段凭证", msg)

    def test_self_operated_vessel_without_segment_still_passes(self):
        voyage, _ = VoyageService().create_entry({
            "船舶编号": 3, "航线编号": 3, "计划离港": "2026-12-01"})
        ok, msg, _ = validate_voyage_segment(voyage)
        self.assertTrue(ok, msg)


class TestExpiredOccupancy(CharterSegmentTestBase):
    def test_waitlist_can_still_query_after_expiry(self):
        submit_request(1, "保留", "甲航运")
        second = submit_request(2, "保留", "乙航运")
        expire_segment(1)
        queried = CharterService().query_ticket(second["待处理号"], "乙航运")
        self.assertTrue(queried["ok"])
        self.assertEqual(queried["item"]["status"], "候补中")
        self.assertIn("失效", queried["item"]["办理结果"])


if __name__ == "__main__":
    unittest.main()
