import { Component, onWillStart, onWillUnmount, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";

export class InspectionDashboard extends Component {
    static template = "gt_ceramic_dispatch_control.InspectionDashboard";
    props = useProps(standardActionServiceProps);

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ loading: true, error: "", data: null, options: {}, filters: {}, offset: 0, period: "all" });
        this.sequence = 0;
        this.filterFields = [
            ["company_ids", _t("Company")], ["warehouse_id", _t("Warehouse")],
            ["customer_id", _t("Customer")], ["product_id", _t("Product")],
            ["shade_id", _t("Shade")], ["calibre_id", _t("Calibre")],
        ];
        onWillStart(() => this.refresh(true));
        onWillUnmount(() => { this.sequence++; });
    }

    async refresh(loadOptions = false) {
        const request = ++this.sequence;
        this.state.loading = true;
        this.state.error = "";
        const filters = { ...this.state.filters };
        try {
            const data = await this.orm.call("gt.ceramic.dispatch", "get_inspection_dashboard", [filters, this.state.offset]);
            const options = loadOptions ? await this.orm.call("gt.ceramic.dispatch", "get_inspection_filter_options", [filters.company_ids || null]) : this.state.options;
            if (request === this.sequence) {
                this.state.data = data;
                this.state.options = options;
            }
        } catch {
            if (request === this.sequence) {
                this.state.data = null;
                this.state.error = _t("Inspection data could not be loaded. Check your filters and access, then refresh.");
            }
        } finally {
            if (request === this.sequence) this.state.loading = false;
        }
    }

    async changeFilter(key, event) {
        const value = event.target.value;
        if (key === "company_ids") {
            const { date_from, date_to } = this.state.filters;
            this.state.filters = value ? { company_ids: [Number(value)] } : {};
            if (date_from) this.state.filters.date_from = date_from;
            if (date_to) this.state.filters.date_to = date_to;
        } else if (value) {
            this.state.filters[key] = Number(value);
        } else {
            delete this.state.filters[key];
        }
        this.state.offset = 0;
        await this.refresh(key === "company_ids");
    }

    async dateChange(key, event) {
        this.state.period = "custom";
        this.state.filters[key] = event.target.value;
        this.state.offset = 0;
        await this.refresh();
    }

    async shortcut(event) {
        const { DateTime } = luxon;
        const today = DateTime.now().setZone(user.context.tz || "UTC").startOf("day");
        const mode = event.target.value;
        this.state.period = mode;
        if (mode === "all") {
            delete this.state.filters.date_from;
            delete this.state.filters.date_to;
        } else if (mode !== "custom") {
            const start = mode === "week" ? today.startOf("week") : mode === "month" ? today.startOf("month") : mode === "30" ? today.minus({ days: 29 }) : today;
            const end = mode === "week" ? today.endOf("week") : mode === "month" ? today.endOf("month") : today;
            this.state.filters.date_from = start.toISODate();
            this.state.filters.date_to = end.toISODate();
        }
        this.state.offset = 0;
        await this.refresh();
    }

    async page(direction) {
        this.state.offset = Math.max(0, this.state.offset + direction * 20);
        await this.refresh();
    }

    openDomain(domain) {
        return this.action.doAction({ type: "ir.actions.act_window", name: _t("Physical Verification Reporting"),
            res_model: "gt.ceramic.dispatch", views: [[false, "list"], [false, "form"]], domain });
    }

    openRecord(id) {
        return this.action.doAction({ type: "ir.actions.act_window", res_model: "gt.ceramic.dispatch", res_id: id, views: [[false, "form"]] });
    }
}

registry.category("actions").add("gt_ceramic_dispatch_control.inspection_dashboard", InspectionDashboard);
