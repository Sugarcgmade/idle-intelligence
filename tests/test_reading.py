from idle_intelligence.reports import dashboard, map_page, markdown
from tests.support import Case


class Reading(Case):
    def test_current_result_starts_with_short_reading_and_escapes_text(self):
        uid = self.delivered()
        task = self.store.get(uid)
        reading = task["research_evidence"]["reading"]
        reading["one_minute"] = "<script>untrusted()</script>"
        page = dashboard([task], self.policy, [])
        self.assertNotIn(reading["one_minute"], page)
        panel = page.split('class="research-reading">', 1)[1]
        self.assertLess(panel.index("&lt;script&gt;"), panel.index("5 分钟"))
        self.assertLess(panel.index("5 分钟"), panel.index("深入阅读"))
        self.assertIn("查看验证依据", panel)
        self.assertIn("独立复核署名和模型", panel)
        handoff = markdown(task, self.store.events(uid))
        self.assertLess(handoff.index("### 1 分钟"), handoff.index("## 科研立项"))
        self.assertIn("独立复核署名和模型", handoff)

    def test_pause_is_visible_on_all_live_tasks_and_map_links_are_safe(self):
        uid = self.delivered()
        child = self.new({"track": "research", "title": "follow-up <b>claim</b>"})
        admission = self.assessment()
        admission.pop("tier", None)
        admission.update(topic=uid, basis="A new observation")
        self.engine.plan(child, "owner", "follow up", "compare", admission)
        self.engine.research.link(child, "owner", "refutes", uid, "A < B")
        self.engine.research.control(uid, "owner", "pause", "pending", "new evidence")
        tasks = self.store.tasks()
        page = dashboard(tasks, self.policy, [])
        self.assertIn('data-state="paused"', page)
        self.assertIn("课题已暂停", page)
        self.assertIn('data-state="delivered"', page)
        view = map_page(tasks)
        self.assertIn('class="edge"', view)
        self.assertIn("反驳 →", view)
        self.assertIn("A &lt; B", view)
        self.assertNotIn("<b>claim</b>", view)
        self.engine.research.control(uid, "owner", "restart", "new observation", "evidence")
        resumed = map_page(self.store.tasks())
        self.assertIn("最近重启依据", resumed)
        self.assertIn("new observation", resumed)
        self.assertNotIn("状态依据", resumed)
