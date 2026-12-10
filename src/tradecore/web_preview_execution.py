"""Consume the displayed preview before delegating any write to its bound desk."""


class PreviewExecution:
    def execute_preview(self, preview_id):
        gate = self._preview_gate()
        if gate:
            return {"_http_status": gate[0], **gate[1]}
        ident = str(preview_id or "")
        if self.registered_previews:
            plan, err = self.previews.consume(ident, audience=self.preview_audience, client=self.desk)
            if err == "PREVIEW_CONSUMED":
                return self.previews.receipt(plan, self.desk)
        else:
            plan, err = self.previews.consume(ident)
        if err or not plan:
            return {"success": False, "error": {"code": err or "PREVIEW_INVALID", "message": {
                "PREVIEW_EXPIRED": "Preview expired. Generate a new preview.",
                "PREVIEW_CONSUMED": "Preview already used. Generate a new preview.",
                "PREVIEW_INVALID": "Invalid preview. Generate a new preview.",
            }.get(err or "", "Invalid preview.")}}
        if self.registered_previews and not plan.get("request"):
            return {"success": False, "error": {"code": "PREVIEW_INVALID", "message": "Re-open preview."}}
        result = self._execute_plan(plan, preview_id)
        if self.registered_previews:
            result["operation_id"] = plan["operation_id"]
            self.previews.remember(plan, result)
        return result

    def _issue_plan(self, plan, *, ladder_disabled=False):
        if not self.registered_previews:
            return {"preview_id": self.previews.issue(plan)}
        plan["audience"] = self.preview_audience
        if self.preview_audience == "webtrade2":
            plan["dry_run"] = self.dry_run
            if plan["kind"] == "ladder":
                plan["ladder_disabled"] = ladder_disabled
        ident = self.previews.issue_write(plan, None if ladder_disabled else self.desk)
        return {"preview_id": ident, "operation_id": plan["operation_id"],
                **({"dry_run": self.dry_run} if self.preview_audience == "webtrade2" else {})}
