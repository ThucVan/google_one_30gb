#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Plan A: 30GB + Gmail Add On → 30GB + AI Ultra → AI Ultra.

Chỉ tạo tham số thanh toán Billing 9.1.0 và mở màn hình thanh toán Google Play, không tự động bấm mua.
"""

import argparse
import html
import json
import re
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

STAGE_INITIAL = "initial"
STAGE_ADD_ULTRA = "add-ultra"
STAGE_STRIP_BASE = "strip-base"
STAGE_AUTO = "auto"
STAGE_INSPECT = "inspect"

BASE_SKU = "g1.30gb"
GMAIL_SKU = "g1.workspace_addon"
ULTRA_SKU = "g1.ai.pro"
WITHOUT_PRORATION = 3
DEFAULT_STATE_PATH = "multiline-ultra-report/plan-a-state.json"
DEFAULT_BILLING_MODULE = "/data/local/tmp/module_910.apk"
DEFAULT_BILLING_MODULE_SOURCE = str(
    Path(__file__).resolve().parent / "modules" / "module_910.apk"
)


class OfferSelectionError(ValueError):
    """Không có Offer nào đáp ứng điều kiện của giai đoạn hiện tại."""


class StateError(RuntimeError):
    """Trạng thái đơn hàng hoặc thiết bị chưa đủ điều kiện để tiếp tục."""


class UserAborted(RuntimeError):
    """Người dùng chưa xác nhận kết quả thanh toán."""


def _micros(value):
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def select_regular_offer(offers, product_id):
    """Chọn Offer trả phí thường theo tháng (1 giai đoạn P1M)."""
    for row in offers:
        if row.get("product") != product_id or not row.get("token"):
            continue
        phases = row.get("phases")
        if not isinstance(phases, list) or len(phases) != 1:
            continue
        recurring = phases[0]
        if recurring.get("period") == "P1M" and (_micros(recurring.get("micros")) or 0) > 0:
            return row
    raise OfferSelectionError("%s không có Offer trả phí thường 1 giai đoạn P1M" % product_id)


def _offer_micros(row):
    return _micros(row["phases"][0]["micros"]) or 0


class StateStore:
    """Lưu purchaseToken mới nhất và Offer token của từng gói phục vụ chuyển đổi liên tiếp."""

    VERSION = 1

    def __init__(self, path):
        self.path = Path(path)

    @staticmethod
    def empty():
        return {
            "version": StateStore.VERSION,
            "latest_token": "",
            "account": "",
            "products": [],
            "offer_tokens": {},
            "last_stage": "",
            "history": [],
        }

    def load(self):
        if not self.path.exists():
            return self.empty()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StateError("Không thể đọc trạng thái đơn hàng: %s" % exc) from exc
        valid = (
            isinstance(data, dict)
            and data.get("version") == self.VERSION
            and isinstance(data.get("latest_token"), str)
            and isinstance(data.get("products"), list)
            and isinstance(data.get("offer_tokens"), dict)
            and isinstance(data.get("last_stage"), str)
            and isinstance(data.get("history"), list)
        )
        if not valid:
            raise StateError("Định dạng tệp trạng thái đơn hàng không hợp lệ; hãy sao lưu tệp rồi chạy lại từ initial")
        return data

    def save(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def record(self, purchase, offer_tokens, stage):
        token = purchase.get("purchaseToken") if purchase else ""
        if not token:
            raise StateError("Thiếu purchaseToken mới nhất, dừng các bước tiếp theo")
        state = self.load()
        state["latest_token"] = token
        state["account"] = purchase.get("account") or state.get("account", "")
        state["products"] = list(purchase.get("products") or [])
        merged = dict(state.get("offer_tokens") or {})
        merged.update({key: value for key, value in offer_tokens.items() if value})
        state["offer_tokens"] = merged
        state["last_stage"] = stage
        state["history"].append({
            "stage": stage,
            "purchaseToken": token,
            "products": state["products"],
            "purchaseTime": purchase.get("purchaseTime", 0),
        })
        state["history"] = state["history"][-20:]
        self.save(state)
        return state


def build_launch_message(stage, offers, state):
    """Tạo thông điệp launch cho Frida theo các giai đoạn cố định của Plan A."""
    saved_tokens = state.get("offer_tokens") or {}
    old_token = "" if stage == STAGE_INITIAL else state.get("latest_token") or ""
    if stage != STAGE_INITIAL and not old_token:
        raise StateError("Chưa có purchaseToken của bước trước; vui lòng hoàn thành bước trước đó")

    if stage == STAGE_INITIAL:
        items = [
            {"product": BASE_SKU, "offerToken": select_regular_offer(offers, BASE_SKU)["token"], "keep": False},
            {"product": GMAIL_SKU, "offerToken": select_regular_offer(offers, GMAIL_SKU)["token"], "keep": False},
        ]
    elif stage == STAGE_ADD_ULTRA:
        base_token = saved_tokens.get(BASE_SKU)
        if not base_token:
            raise StateError("Thiếu Offer token gốc của gói 30GB; vui lòng chạy lại từ initial")
        items = [
            {"product": BASE_SKU, "offerToken": base_token, "keep": True},
            {
                "product": ULTRA_SKU,
                "offerToken": select_regular_offer(offers, ULTRA_SKU)["token"],
                "keep": False,
                "replaceFrom": GMAIL_SKU,
                "replacementMode": WITHOUT_PRORATION,
            },
        ]
    elif stage == STAGE_STRIP_BASE:
        # Đồng nhất với g1_planA/fix_ultra.py: Ultra dùng KEEP_EXISTING, không truyền offerToken.
        # Gói 30GB không nằm trong danh sách mới và không giữ lại nên Google Play sẽ đánh dấu gỡ bỏ.
        items = [{"product": ULTRA_SKU, "offerToken": "", "keep": True}]
    else:
        raise ValueError("Giai đoạn không được hỗ trợ: %s" % stage)

    message = {
        "action": "launch",
        "stage": stage,
        "oldToken": old_token,
        "items": items,
        "expectedProducts": [row["product"] for row in items],
    }
    if stage == STAGE_INITIAL:
        message["expectedTotalMicros"] = (
            _offer_micros(select_regular_offer(offers, BASE_SKU))
            + _offer_micros(select_regular_offer(offers, GMAIL_SKU))
        )
    elif stage == STAGE_ADD_ULTRA:
        message["expectedCombinedMicros"] = (
            _offer_micros(select_regular_offer(offers, BASE_SKU))
            + _offer_micros(select_regular_offer(offers, ULTRA_SKU))
        )
    elif stage == STAGE_STRIP_BASE:
        # Bước 3 chỉ dùng KEEP_EXISTING cấp item, không đặt replacementMode toàn cục.
        message["expectedUltraMicros"] = _offer_micros(select_regular_offer(offers, ULTRA_SKU))
        message["expectedCombinedMicros"] = (
            _offer_micros(select_regular_offer(offers, BASE_SKU))
            + _offer_micros(select_regular_offer(offers, ULTRA_SKU))
        )
    return message


FRIDA_JS = r'''// Plan A: Thay thế cấp Item trên Billing 9.1.0, không tự động xác nhận mua.
var dexLoader = null, ctxRef = null, clientRef = null;
var pdMap = {}, replacementParamsClass = null, billingReady = false, pending = [];
var reconnectTimer = null;
var KEEP_EXISTING = 6;
function L(value) { Java.classFactory.loader = value; }
function S(value) { send(value); }

function getActivity() {
  L(null);
  try {
    var AT = Java.use("android.app.ActivityThread");
    var Activity = Java.use("android.app.Activity");
    var activities = AT.currentActivityThread().mActivities.value;
    var iterator = activities.values().iterator();
    while (iterator.hasNext()) {
      var record = iterator.next();
      var field = record.getClass().getDeclaredField("activity");
      field.setAccessible(true);
      var activity = Java.cast(field.get(record), Activity);
      if (!activity.isFinishing() && !activity.isDestroyed()) return activity;
    }
  } catch (e) { S({ev: "error", where: "getActivity", message: String(e)}); }
  return null;
}

function queryProducts(products) {
  L(dexLoader);
  var Product = Java.use("com.android.billingclient.api.QueryProductDetailsParams$Product");
  var Params = Java.use("com.android.billingclient.api.QueryProductDetailsParams");
  var Listener = Java.use("com.android.billingclient.api.ProductDetailsResponseListener");
  var callback = Java.registerClass({
    name: "pa.Q" + Date.now(), implements: [Listener], methods: {
      onProductDetailsResponse: function(result, detailsOrResult, maybeList) {
        try {
          L(dexLoader);
          var list = maybeList || (detailsOrResult && detailsOrResult.getProductDetailsList
            ? detailsOrResult.getProductDetailsList() : detailsOrResult);
          var code = result.getResponseCode();
          if (code !== 0) {
            S({ev: "error", where: "queryProducts", code: code,
               message: String(result.getDebugMessage() || "")});
            return;
          }
          var PD = Java.use("com.android.billingclient.api.ProductDetails");
          var Offer = Java.use("com.android.billingclient.api.ProductDetails$SubscriptionOfferDetails");
          var Phase = Java.use("com.android.billingclient.api.ProductDetails$PricingPhase");
          var rows = [];
          pdMap = {};
          for (var i = 0; list && i < list.size(); i++) {
            var pd = Java.cast(list.get(i), PD);
            var productId = String(pd.getProductId());
            pdMap[productId] = pd;
            var offers = pd.getSubscriptionOfferDetails();
            if (!offers) continue;
            for (var j = 0; j < offers.size(); j++) {
              var offer = Java.cast(offers.get(j), Offer);
              var phaseList = offer.getPricingPhases().getPricingPhaseList();
              var phases = [];
              for (var k = 0; k < phaseList.size(); k++) {
                var phase = Java.cast(phaseList.get(k), Phase);
                phases.push({
                  micros: String(phase.getPriceAmountMicros()),
                  period: String(phase.getBillingPeriod()),
                  cycles: phase.getBillingCycleCount(),
                  formatted: String(phase.getFormattedPrice())
                });
              }
              rows.push({
                product: productId,
                id: String(offer.getOfferId()),
                token: String(offer.getOfferToken()),
                title: String(pd.getTitle()),
                phases: phases
              });
            }
          }
          S({ev: "offers", rows: rows});
        } catch (e) { S({ev: "error", where: "onProductDetails", message: String(e)}); }
      }
    }
  });
  var requested = Java.use("java.util.ArrayList").$new();
  for (var i = 0; i < products.length; i++) {
    requested.add(Product.newBuilder().setProductId(products[i]).setProductType("subs").build());
  }
  clientRef.queryProductDetailsAsync(Params.newBuilder().setProductList(requested).build(), callback.$new());
}

function launch(message) {
  S({ev: "launch_stage", detail: "begin"});
  L(dexLoader);
  if (!replacementParamsClass) throw new Error("Plan A yêu cầu API thay thế cấp Item của Billing 9.1.0");
  var PDP = Java.use("com.android.billingclient.api.BillingFlowParams$ProductDetailsParams");
  var BFP = Java.use("com.android.billingclient.api.BillingFlowParams");
  var list = Java.use("java.util.ArrayList").$new();
  for (var i = 0; i < message.items.length; i++) {
    var item = message.items[i];
    var pd = pdMap[item.product];
    if (!pd) throw new Error("Chưa tải được ProductDetails: " + item.product);
    var builder = PDP.newBuilder().setProductDetails(pd);
    if (item.keep) {
      var kept = replacementParamsClass.newBuilder()
        .setOldProductId(item.product).setReplacementMode(KEEP_EXISTING).build();
      builder = builder.setSubscriptionProductReplacementParams(kept);
    } else {
      if (!item.offerToken) throw new Error("Thiếu offerToken: " + item.product);
      builder = builder.setOfferToken(item.offerToken);
      if (item.replaceFrom) {
        var replacement = replacementParamsClass.newBuilder()
          .setOldProductId(item.replaceFrom).setReplacementMode(item.replacementMode).build();
        builder = builder.setSubscriptionProductReplacementParams(replacement);
      }
    }
    list.add(builder.build());
  }
  var flow = BFP.newBuilder().setProductDetailsParamsList(list);
  if (message.oldToken) {
    var SUP = Java.use("com.android.billingclient.api.BillingFlowParams$SubscriptionUpdateParams");
    var update = SUP.newBuilder().setOldPurchaseToken(message.oldToken);
    if (message.replacementMode) update = update.setSubscriptionReplacementMode(message.replacementMode);
    flow = flow.setSubscriptionUpdateParams(update.build());
  }
  S({ev: "launch_stage", detail: "params_built", items: message.items.length});
  var params = flow.build();
  var activity = getActivity();
  if (!activity) { S({ev: "error", where: "launch", message: "Không có Activity khả dụng"}); return; }
  L(null);
  var Handler = Java.use("android.os.Handler"), Looper = Java.use("android.os.Looper");
  var Runnable = Java.use("java.lang.Runnable");
  var runner = Java.registerClass({
    name: "pa.R" + Date.now(), implements: [Runnable], methods: {
      run: function() {
        try {
          L(dexLoader);
          var Activity = Java.use("android.app.Activity");
          var result = clientRef.launchBillingFlow(Java.cast(activity, Activity), params);
          S({ev: "launched", stage: message.stage, code: result.getResponseCode(),
             message: String(result.getDebugMessage() || "")});
        } catch (e) { S({ev: "error", where: "launchBillingFlow", message: String(e)}); }
      }
    }
  });
  Handler.$new(Looper.getMainLooper()).post(runner.$new());
}

function queryPurchases() {
  L(dexLoader);
  var Params = Java.use("com.android.billingclient.api.QueryPurchasesParams");
  var Listener = Java.use("com.android.billingclient.api.PurchasesResponseListener");
  var callback = Java.registerClass({
    name: "pa.P" + Date.now(), implements: [Listener], methods: {
      onQueryPurchasesResponse: function(result, list) {
        try {
          var rows = [];
          var Purchase = Java.use("com.android.billingclient.api.Purchase");
          for (var i = 0; list && i < list.size(); i++) {
            var purchase = Java.cast(list.get(i), Purchase);
            var source = purchase.getProducts(), products = [];
            for (var j = 0; j < source.size(); j++) products.push(String(source.get(j)));
            var orderId = "";
            try { orderId = String(purchase.getOrderId() || ""); } catch (_) {}
            rows.push({
              products: products,
              purchaseToken: String(purchase.getPurchaseToken()),
              purchaseTime: Number(String(purchase.getPurchaseTime())),
              purchaseState: purchase.getPurchaseState(),
              acknowledged: purchase.isAcknowledged(),
              orderId: orderId
            });
          }
          S({ev: "purchases", code: result.getResponseCode(), rows: rows});
        } catch (e) { S({ev: "error", where: "queryPurchases", message: String(e)}); }
      }
    }
  });
  clientRef.queryPurchasesAsync(Params.newBuilder().setProductType("subs").build(), callback.$new());
}

function handle(message) {
  try {
    if (message.action === "query") queryProducts(message.products || []);
    else if (message.action === "launch") launch(message);
    else if (message.action === "verify") queryPurchases();
  } catch (e) { S({ev: "error", where: String(message.action || "command"), message: String(e)}); }
}

function commandHandler(message) {
  if (!billingReady) pending.push(message);
  else handle(message);
  recv("command", commandHandler);
}
recv("command", commandHandler);

function boot() {
  Java.perform(function() {
    try {
      L(null);
      ctxRef = Java.use("android.app.ActivityThread").currentApplication().getApplicationContext();
      var Dex = Java.use("dalvik.system.DexClassLoader");
      dexLoader = Dex.$new("/data/local/tmp/module_910.apk",
        ctxRef.getCodeCacheDir().getAbsolutePath(), null, ctxRef.getClassLoader());
      L(dexLoader);
      var BillingClient = Java.use("com.android.billingclient.api.BillingClient");
      var PurchaseListener = Java.use("com.android.billingclient.api.PurchasesUpdatedListener");
      var listener = Java.registerClass({
        name: "pa.L" + Date.now(), implements: [PurchaseListener], methods: {
          onPurchasesUpdated: function(result, purchases) {
            S({ev: "purchase_cb", code: result.getResponseCode(),
               message: String(result.getDebugMessage() || "")});
          }
        }
      });
      var builder = BillingClient.newBuilder(ctxRef).setListener(listener.$new());
      try {
        var Pending = Java.use("com.android.billingclient.api.PendingPurchasesParams");
        builder.enablePendingPurchases(Pending.newBuilder().enableOneTimeProducts().build());
      } catch (_) {
        try { builder.enablePendingPurchases(); } catch (_) {}
      }
      clientRef = builder.build();
      try {
        replacementParamsClass = Java.use("com.android.billingclient.api.BillingFlowParams$ProductDetailsParams$SubscriptionProductReplacementParams");
      } catch (_) { replacementParamsClass = null; }
      var StateListener = Java.use("com.android.billingclient.api.BillingClientStateListener");
      var stateListener = Java.registerClass({
        name: "pa.S" + Date.now(), implements: [StateListener], methods: {
          onBillingSetupFinished: function(result) {
            var code = result.getResponseCode();
            if (code !== 0) {
              S({ev: "error", where: "billingSetup", code: code,
                 message: String(result.getDebugMessage() || "")});
              return;
            }
            if (!replacementParamsClass) {
              S({ev: "error", where: "billingSetup", message: "Không tìm thấy API thay thế cấp Item của Billing 9.1.0"});
              return;
            }
            billingReady = true;
            S({ev: "ready"});
            for (var i = 0; i < pending.length; i++) handle(pending[i]);
            pending = [];
          },
          onBillingServiceDisconnected: function() {
            billingReady = false;
            S({ev: "disconnected"});
            if (reconnectTimer) return;
            reconnectTimer = setTimeout(function() {
              reconnectTimer = null;
              try {
                L(dexLoader);
                clientRef.startConnection(stateListener.$new());
                S({ev: "reconnecting"});
              } catch (e) {
                S({ev: "error", where: "billingReconnect", message: String(e)});
              }
            }, 1000);
          }
        }
      });
      clientRef.startConnection(stateListener.$new());
    } catch (e) { S({ev: "error", where: "boot", message: String(e)}); }
  });
}

var tries = 0;
var timer = setInterval(function() {
  try {
    L(null);
    var app = Java.use("android.app.ActivityThread").currentApplication();
    tries++;
    if (app || tries > 10) { clearInterval(timer); boot(); }
  } catch (_) {
    tries++;
    if (tries > 10) { clearInterval(timer); boot(); }
  }
}, 400);
setInterval(function() {}, 1000);
'''


def auto_stages(state=None):
    stages = [STAGE_INITIAL, STAGE_ADD_ULTRA, STAGE_STRIP_BASE]
    last_stage = (state or {}).get("last_stage") or ""
    if last_stage in stages:
        return stages[stages.index(last_stage) + 1:]
    return stages


def can_advance(launched, purchase):
    return bool(
        launched and launched.get("code") == 0 and purchase and purchase.get("purchaseToken")
    )


def select_stage_purchase(purchases, expected_products, previous_tokens=()):
    expected = set(expected_products)
    if isinstance(previous_tokens, str):
        previous_tokens = {previous_tokens}
    else:
        previous_tokens = set(previous_tokens)
    candidates = []
    for row in purchases:
        if row.get("purchaseState", 1) != 1:
            continue
        token = row.get("purchaseToken") or ""
        if not token or token in previous_tokens:
            continue
        if expected == set(row.get("products") or []):
            candidates.append(row)
    if not candidates:
        return None
    return max(candidates, key=lambda row: int(row.get("purchaseTime") or 0))


def select_deferred_strip_purchase(purchases, previous_token, previous_tokens=()):
    """Sau khi xác nhận thủ công, chấp nhận đơn hàng mới chỉ có Ultra hoặc thay đổi trì hoãn vẫn giữ gói kết hợp trong chu kỳ hiện tại."""
    excluded = {previous_tokens} if isinstance(previous_tokens, str) else set(previous_tokens)
    excluded.add(previous_token)
    immediate = select_stage_purchase(purchases, {ULTRA_SKU}, excluded)
    if immediate:
        return immediate
    previous_time = max([
        _micros(row.get("purchaseTime")) or 0
        for row in purchases if row.get("purchaseToken") == previous_token
    ] or [0])
    candidates = []
    for row in purchases:
        token = row.get("purchaseToken") or ""
        purchase_time = _micros(row.get("purchaseTime")) or 0
        if row.get("purchaseState", 1) != 1 or not token:
            continue
        if set(row.get("products") or []) != {BASE_SKU, ULTRA_SKU}:
            continue
        if token in excluded and token != previous_token:
            continue
        if token != previous_token and previous_time and purchase_time < previous_time:
            continue
        candidates.append(row)
    if not candidates:
        return None
    return max(candidates, key=lambda row: _micros(row.get("purchaseTime")) or 0)


def library_row_to_purchase(raw, account=""):
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    token = data.get("purchaseToken") or ""
    products = data.get("productIds") or []
    if not products and data.get("productId"):
        products = [data["productId"]]
    if not token or not products:
        return None
    row = {
        "products": products,
        "purchaseToken": token,
        "purchaseTime": data.get("purchaseTime", 0),
        "purchaseState": 1 if data.get("purchaseState") == 0 else 0,
        "orderId": data.get("orderId", ""),
    }
    if account:
        row["account"] = account
    return row


def query_library_purchases(device):
    """Đọc trực tiếp cơ sở dữ liệu Play library.db để tránh lỗi nạp lớp / hết thời gian chờ của callback Frida Purchase."""
    remote = "/data/local/tmp/plan_a_library_live.db"
    local = Path("multiline-ultra-report/library-live.db")
    local.parent.mkdir(parents=True, exist_ok=True)
    device.sh(
        "shell",
        "cp /data/data/com.android.vending/databases/library.db %s 2>/dev/null; chmod 666 %s" % (
            remote, remote,
        ),
    )
    device.sh("pull", remote, str(local), check=True)
    import sqlite3
    con = sqlite3.connect(str(local))
    try:
        raw_rows = con.execute(
            "select account, inapp_purchase_data from ownership where doc_id like '%g1.%'"
        ).fetchall()
    finally:
        con.close()
    rows = [library_row_to_purchase(raw, account) for account, raw in raw_rows]
    return [row for row in rows if row]


def products_for_query(stage):
    if stage == STAGE_INITIAL:
        return [BASE_SKU, GMAIL_SKU]
    if stage == STAGE_ADD_ULTRA:
        return [BASE_SKU, ULTRA_SKU]
    if stage == STAGE_STRIP_BASE:
        return [BASE_SKU, ULTRA_SKU]
    return [BASE_SKU, GMAIL_SKU, ULTRA_SKU]


def validate_stage_state(stage, state):
    prerequisites = {
        STAGE_ADD_ULTRA: (STAGE_INITIAL, {BASE_SKU, GMAIL_SKU}),
        STAGE_STRIP_BASE: (STAGE_ADD_ULTRA, {BASE_SKU, ULTRA_SKU}),
    }
    if stage not in prerequisites:
        return
    previous_stage, expected_products = prerequisites[stage]
    if state.get("last_stage") != previous_stage or set(state.get("products") or []) != expected_products:
        raise StateError(
            "Trạng thái không khớp với %s; vui lòng hoàn thành %s trước và đối chiếu gói %s" % (
                stage, previous_stage, sorted(expected_products),
            )
        )


def select_completed_stage_purchase(stage, state, purchases, current_account=""):
    """Nhận diện giai đoạn đã hoàn tất trong cơ sở dữ liệu đơn hàng nhưng chưa kịp ghi cục bộ để tránh mở lại màn hình thanh toán."""
    expected_by_stage = {
        STAGE_INITIAL: {BASE_SKU, GMAIL_SKU},
        STAGE_ADD_ULTRA: {BASE_SKU, ULTRA_SKU},
        STAGE_STRIP_BASE: {ULTRA_SKU},
    }
    expected = expected_by_stage.get(stage)
    if expected is None:
        return None
    history = state.get("history") or []
    previous_tokens = {state.get("latest_token") or ""}
    previous_tokens.update(row.get("purchaseToken") or "" for row in history)
    last_time = max([_micros(row.get("purchaseTime")) or 0 for row in history] or [0])
    account = current_account or state.get("account") or ""
    candidates = []
    for row in purchases:
        token = row.get("purchaseToken") or ""
        purchase_time = _micros(row.get("purchaseTime")) or 0
        if row.get("purchaseState", 1) != 1 or not token or token in previous_tokens:
            continue
        if account and (row.get("account") or "").lower() != account.lower():
            continue
        if set(row.get("products") or []) != expected:
            continue
        if last_time and purchase_time < last_time:
            continue
        candidates.append(row)
    if not candidates:
        return None
    return max(candidates, key=lambda row: _micros(row.get("purchaseTime")) or 0)


def refresh_stage_token(stage, state, purchases, current_account=""):
    """Trước khi đổi gói, cập nhật trạng thái cục bộ bằng token mới nhất cùng tài khoản từ cơ sở dữ liệu đơn hàng."""
    if stage not in (STAGE_ADD_ULTRA, STAGE_STRIP_BASE):
        return state
    required = {BASE_SKU, GMAIL_SKU} if stage == STAGE_ADD_ULTRA else {BASE_SKU, ULTRA_SKU}
    account = current_account or state.get("account") or ""
    candidates = []
    for row in purchases:
        if row.get("purchaseState", 1) != 1:
            continue
        if account and (row.get("account") or "").lower() != account.lower():
            continue
        if set(row.get("products") or []) == required:
            candidates.append(row)
    if not candidates:
        raise StateError("Không tìm thấy token hợp lệ để chuyển đổi trong đơn hàng Google Play hiện tại; hãy kiểm tra tài khoản hoặc làm mới bộ nhớ đệm")
    latest = max(candidates, key=lambda row: int(row.get("purchaseTime") or 0))
    state["latest_token"] = latest["purchaseToken"]
    state["products"] = list(latest.get("products") or [])
    state["account"] = latest.get("account") or state.get("account") or current_account
    return state


class StageController:
    def __init__(self, bridge, store, confirm, verify_retries=1, retry_delay=0,
                 allow_deferred=False):
        self.bridge = bridge
        self.store = store
        self.confirm = confirm
        self.verify_retries = max(1, verify_retries)
        self.retry_delay = max(0, retry_delay)
        self.allow_deferred = allow_deferred

    def run(self, stage):
        state = self.store.load()
        current_account = getattr(self.bridge, "current_account", "") or ""
        state_account = state.get("account") or ""
        if current_account and state_account and current_account.lower() != state_account.lower():
            raise StateError(
                "Tệp trạng thái thuộc về %s, tài khoản hiện tại là %s; vui lòng dùng tệp --state tương ứng" % (
                    state_account, current_account,
                )
            )
        def verified_purchases():
            rows = self.bridge.verify()
            if not current_account:
                return rows
            return [
                row for row in rows
                if (row.get("account") or "").lower() == current_account.lower()
            ]

        purchases = None
        if stage == STAGE_STRIP_BASE and not state.get("last_stage"):
            purchases = verified_purchases()
            active_combined = [
                row for row in purchases
                if row.get("purchaseState", 1) == 1
                and set(row.get("products") or []) == {BASE_SKU, ULTRA_SKU}
                and row.get("purchaseToken")
            ]
            if active_combined:
                latest = max(active_combined, key=lambda row: int(row.get("purchaseTime") or 0))
                state["last_stage"] = STAGE_ADD_ULTRA
                state["latest_token"] = latest["purchaseToken"]
                state["products"] = list(latest.get("products") or [])
                state["account"] = latest.get("account") or state.get("account") or current_account
                print(
                    "Đã phát hiện gói Bước 2 (30GB + AI Ultra) đang hoạt động trên Google Play; "
                    "tự động khôi phục trạng thái để chạy tiếp Bước 3.",
                    flush=True,
                )

        validate_stage_state(stage, state)

        if purchases is None:
            purchases = verified_purchases()
        completed = select_completed_stage_purchase(stage, state, purchases, current_account)
        offers = self.bridge.query(products_for_query(stage))
        if completed:
            # Khi trạng thái cục bộ chậm hơn cơ sở dữ liệu đơn hàng, chỉ bổ sung bản ghi, tuyệt đối không mở lại màn hình thanh toán.
            message = build_launch_message(stage, offers, state)
            offer_tokens = {row["product"]: row["offerToken"] for row in message["items"]}
            self.store.record(completed, offer_tokens, stage)
            print("Đã tìm thấy đơn hàng hoàn tất cho %s; chỉ cập nhật trạng thái, không mở lại màn hình thanh toán." % stage, flush=True)
            return completed

        state = refresh_stage_token(stage, state, purchases, current_account)
        message = build_launch_message(stage, offers, state)
        previous_tokens = {row.get("purchaseToken") for row in purchases if row.get("purchaseToken")}
        previous_tokens.add(message["oldToken"])
        launched = self.bridge.launch(message)
        if launched.get("code") != 0:
            raise StateError("Mở màn hình thanh toán thất bại: %s" % launched.get("message", launched))
        def find_stage_purchase():
            rows = verified_purchases()
            if stage == STAGE_STRIP_BASE and self.allow_deferred:
                return select_deferred_strip_purchase(
                    rows, message["oldToken"], previous_tokens,
                )
            return select_stage_purchase(
                rows, message["expectedProducts"], previous_tokens,
            )

        if not self.confirm(message, find_stage_purchase):
            raise UserAborted("Chưa xác nhận mua hàng, dừng quy trình")

        purchase = None
        for attempt in range(self.verify_retries):
            purchase = find_stage_purchase()
            if purchase or attempt + 1 >= self.verify_retries:
                break
            if attempt % 10 == 0:
                print("Đang chờ đơn hàng Google Play đồng bộ… %d/%d" % (
                    attempt + 1, self.verify_retries,
                ), flush=True)
            time.sleep(self.retry_delay)
        if not can_advance(launched, purchase):
            raise StateError("Không đối chiếu được đơn hàng mới khớp hoàn toàn với gói của bước này; không chuyển sang bước tiếp theo")

        offer_tokens = {row["product"]: row["offerToken"] for row in message["items"]}
        self.store.record(purchase, offer_tokens, stage)
        return purchase

    def run_auto(self):
        return [self.run(stage) for stage in auto_stages(self.store.load())]


def ensure_billing_module(device_module, remote_path, local_source):
    """Billing 9.1.0 bắt buộc đẩy từ tệp APK cục bộ chỉ định rõ, không lùi về bản cũ."""
    if not local_source:
        raise StateError("Bắt buộc phải cung cấp tệp APK cục bộ của Billing 9.1.0")
    source = Path(local_source)
    if not source.is_file():
        raise StateError("Không tồn tại tệp mô-đun Billing cục bộ: %s" % source)
    device_module.sh("push", str(source), remote_path, timeout=120, check=True)


class FridaBridge:
    def __init__(self, timeout=90, frida_port=27042, billing_module=DEFAULT_BILLING_MODULE,
                 billing_module_source=DEFAULT_BILLING_MODULE_SOURCE):
        self.timeout = timeout
        self.frida_port = frida_port
        self.billing_module = billing_module
        self.billing_module_source = billing_module_source
        self.events = {}
        self.payloads = {}
        self.session = None
        self.script = None
        self.device = None

    def __enter__(self):
        import frida
        import plan_a_device as device

        self.device = device
        device.ADB = device.find_adb()
        device.pick_device()
        device.ensure_root()
        device.ensure_network()
        self.current_account = device.current_google_account()
        device.stop_frida_server()
        device.ensure_vending()
        pid = device.launch_app()
        if not pid:
            raise StateError("Khởi chạy tiến trình Google One thất bại")
        try:
            device.ensure_frida_server(self.frida_port)
            ensure_billing_module(device, self.billing_module, self.billing_module_source)
            device.sh("forward", "tcp:%d" % self.frida_port, "tcp:%d" % self.frida_port)
            remote = frida.get_device_manager().add_remote_device("127.0.0.1:%d" % self.frida_port)
            self.session = remote.attach(pid)
            source = FRIDA_JS.replace(DEFAULT_BILLING_MODULE, self.billing_module)
            self.script = self.session.create_script(source)
            self.script.on("message", self._on_message)
            self.script.load()
            self._wait("ready")
            return self
        except Exception:
            device.stop_frida_server()
            raise

    def __exit__(self, exc_type, exc_value, traceback):
        if self.script:
            try:
                self.script.unload()
            except Exception:
                pass
        if self.session:
            try:
                self.session.detach()
            except Exception:
                pass
        if self.device:
            try:
                self.device.stop_frida_server()
            except Exception:
                pass

    def _on_message(self, message, _data):
        if message.get("type") != "send":
            payload = {"ev": "error", "where": "frida", "message": str(message)}
        else:
            payload = message.get("payload") or {}
        event = payload.get("ev", "")
        if not event:
            return
        if event == "launch_stage":
            print("   [launch] %s" % payload, flush=True)
        elif event == "disconnected":
            print("   [billing] Đã mất kết nối, đang chờ tự động kết nối lại…", flush=True)
        elif event == "reconnecting":
            print("   [billing] Đang kết nối lại…", flush=True)
        self.payloads[event] = payload
        if event in self.events:
            self.events[event].set()
        if event == "error":
            for waiter in self.events.values():
                waiter.set()

    def _wait(self, event):
        if event not in self.payloads and "error" not in self.payloads:
            waiter = self.events.setdefault(event, threading.Event())
            if not waiter.wait(self.timeout):
                raise StateError("Hết thời gian chờ sự kiện Frida: %s" % event)
        if "error" in self.payloads:
            error = self.payloads.pop("error")
            raise StateError("%s: %s" % (error.get("where", "Frida"), error.get("message", error)))
        return self.payloads.get(event) or {}

    def query(self, products):
        print("   [host] query %s" % products, flush=True)
        self.events.setdefault("offers", threading.Event()).clear()
        self.payloads.pop("offers", None)
        self.payloads.pop("error", None)
        self.script.post({"type": "command", "action": "query", "products": products})
        rows = list(self._wait("offers").get("rows") or [])
        print("   [host] offers=%d" % len(rows), flush=True)
        return rows

    def launch(self, message):
        print("   [host] launch %s" % message.get("stage"), flush=True)
        self.events.setdefault("launched", threading.Event()).clear()
        self.payloads.pop("launched", None)
        self.payloads.pop("error", None)
        self.script.post({"type": "command", **message})
        return self._wait("launched")

    def verify(self):
        if not self.device:
            raise StateError("Kết nối thiết bị chưa được thiết lập")
        return query_library_purchases(self.device)


def print_offers(rows):
    for row in rows:
        phases = " → ".join(
            "%s/%s" % (phase.get("formatted"), phase.get("period"))
            for phase in row.get("phases", [])
        )
        print("%s | %s | %s" % (row.get("product"), row.get("id"), phases))


def print_purchases(rows):
    if not rows:
        print("Không tìm thấy gói đăng ký đang hoạt động.")
    for row in sorted(rows, key=lambda item: int(item.get("purchaseTime") or 0), reverse=True):
        token = row.get("purchaseToken") or ""
        print("products=%s | token=%s… | time=%s | state=%s" % (
            ",".join(row.get("products") or []), token[:12], row.get("purchaseTime"), row.get("purchaseState"),
        ))


def price_amounts_micros(text):
    amounts = set()
    for match in re.finditer(r"(?:US\$|JP¥|¥|€|£|\$)\s*([0-9][0-9,]*(?:\.\d+)?)", text):
        value = Decimal(match.group(1).replace(",", ""))
        amounts.add(int((value * 1000000).to_integral_value()))
    for match in re.finditer(r"₫\s*([0-9][0-9.,]*)", text):
        raw = match.group(1).replace(",", "").replace(".", "")
        if raw.isdigit():
            amounts.add(int(raw) * 1000000)
    for match in re.finditer(r"([0-9][0-9.,]*)\s*(?:₫|VND)\b", text, flags=re.IGNORECASE):
        raw = match.group(1).replace(",", "").replace(".", "")
        if raw.isdigit():
            amounts.add(int(raw) * 1000000)
    return amounts


def checkout_valid(message, text):
    text = html.unescape(text)
    amounts = price_amounts_micros(text)
    stage = message.get("stage")
    if stage == STAGE_INITIAL:
        return bool(
            "30 GB" in text
            and "Gmail Professional Add On" in text
            and message.get("expectedTotalMicros") in amounts
        )
    if stage == STAGE_ADD_ULTRA:
        combined = message.get("expectedCombinedMicros")
        starts_today = re.search(
            r"(?:开始日期[：:]\s*今天|Starts\s+today|Starting\s+today|"
            r"Bắt\s+đầu(?:\s+từ)?\s+hôm\s+nay|Ngày\s+bắt\s+đầu[：:]\s*hôm\s+nay)",
            text,
            flags=re.IGNORECASE,
        )
        return bool(
            "30 GB" in text
            and "Google AI Ultra (30 TB)" in text
            and "Gmail Professional Add On" in text
            and combined in amounts
            and not (starts_today and combined in amounts)
        )
    if stage == STAGE_STRIP_BASE:
        return bool(
            "Google AI Ultra (30 TB)" in text
            and "30 GB + Google AI Ultra" not in text
            and message.get("expectedUltraMicros") in amounts
            and message.get("expectedCombinedMicros") not in amounts
        )
    return False


def subscriptions_valid(message, text):
    text = html.unescape(text)
    amounts = price_amounts_micros(text)
    return bool(
        "Google AI Ultra" in text
        and (
            "下次付款" in text
            or "Next payment" in text
            or "Thanh toán tiếp theo" in text
            or "Lần thanh toán tiếp theo" in text
        )
        and message.get("expectedUltraMicros") in amounts
        and message.get("expectedCombinedMicros") not in amounts
    )


def print_checkout_instructions(message):
    print("\nGiai đoạn: %s" % message["stage"])
    for row in message["items"]:
        print("  %s %s" % ("[Giữ lại]" if row["keep"] else "[Thêm/Thay thế]", row["product"]))
    if message["stage"] == STAGE_INITIAL:
        print("Bước 1: Kiểm tra số tiền thanh toán hôm nay, ưu đãi riêng và tổng giá định kỳ của 30GB + Gmail Add On.")
    elif message["stage"] == STAGE_ADD_ULTRA:
        print("Bước 2: Kiểm tra giữ 30GB, thay thế Gmail Add On bằng Ultra, ngày hiệu lực và tổng giá định kỳ.")
    elif message["stage"] == STAGE_STRIP_BASE:
        print("Bước 3: Kiểm tra gỡ 30GB và chỉ giữ Ultra, cùng tổng tiền hôm nay, giá định kỳ và ngày hiệu lực.")
    else:
        raise StateError("Giai đoạn xác nhận không hợp lệ: %s" % message["stage"])


def listen_checkout(message, device, order_completed=None, timeout=60):
    """Lắng nghe song song đơn hàng và màn hình thanh toán; chỉ đối chiếu trang, không tự bấm đăng ký."""
    print_checkout_instructions(message)
    print("Đang theo dõi màn hình thanh toán và đơn hàng (script không tự bấm đăng ký)…", flush=True)
    deadline = time.monotonic() + max(0, timeout)
    next_notice = time.monotonic()
    next_order_check = time.monotonic()
    last_order_error = ""
    while time.monotonic() < deadline:
        try:
            text = device.ui_text()
        except Exception:
            text = ""
        now = time.monotonic()
        if order_completed and now >= next_order_check:
            completed = None
            try:
                completed = order_completed()
                last_order_error = ""
            except Exception as exc:
                if str(exc) != last_order_error:
                    print("Tạm thời chưa đọc được đơn hàng, vẫn tiếp tục theo dõi: %s" % exc, flush=True)
                    last_order_error = str(exc)
            if completed:
                print("Đã phát hiện đơn hàng hoàn tất cho bước này, không cần bấm lại, đang lưu trạng thái…", flush=True)
                return True
            next_order_check = now + 2
        if any(error in text for error in (
            "Play country matches your country of residence",
            "selected Play country",
            "quốc gia Play đã chọn",
            "quốc gia cư trú",
        )):
            raise StateError(
                "Google Play từ chối giao dịch do quốc gia tài khoản Play không khớp với quốc gia cư trú/mạng hiện tại; "
                "hãy kiểm tra lại cài đặt quốc gia Play và hồ sơ thanh toán"
            )
        if any(error in text for error in (
            "您已经拥有此内容", "Duplicate purchase", "屡次停止运行", "我们无法更改您的订阅方案",
            "Bạn đã sở hữu nội dung này", "không thể thay đổi gói thuê bao",
            "keeps stopping", "tiếp tục dừng",
            "Your purchase couldn't be completed", "Không thể hoàn tất giao dịch mua của bạn",
        )):
            raise StateError("Màn hình thanh toán báo lỗi, đã dừng; vui lòng không bấm đăng ký lại")
        if checkout_valid(message, text):
            print("Đã đối chiếu đúng gói và số tiền trên màn hình thanh toán. Vui lòng bấm thủ công «Đăng ký», script đang theo dõi đơn hàng…", flush=True)
            return True
        if now >= next_notice:
            print("Đang chờ màn hình thanh toán dự kiến hoặc đơn hàng hoàn tất; nếu đã đăng ký, vui lòng không bấm lại.", flush=True)
            next_notice = now + 5
        time.sleep(0.5)
    raise StateError("Hết thời gian chờ màn hình thanh toán hoặc đơn hàng hoàn tất; hãy kiểm tra trạng thái đơn hàng trước, không bấm lại")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Plan A: 30GB+Gmail → 30GB+AI Ultra → AI Ultra (xác nhận thủ công)"
    )
    parser.add_argument("--stage", default=STAGE_INSPECT,
                        choices=[STAGE_INSPECT, STAGE_INITIAL, STAGE_ADD_ULTRA, STAGE_STRIP_BASE, STAGE_AUTO])
    parser.add_argument("--state", default=DEFAULT_STATE_PATH, help="Tệp JSON lưu trạng thái đơn hàng cục bộ")
    parser.add_argument("--timeout", type=int, default=90, help="Thời gian chờ tối đa (giây) cho mỗi sự kiện Frida")
    parser.add_argument("--frida-port", type=int, default=27042, help="Cổng Frida đã chuyển tiếp trên máy tính")
    parser.add_argument("--billing-module", default=DEFAULT_BILLING_MODULE,
                        help="Đường dẫn mô-đun Billing 9.1.0 trên thiết bị")
    parser.add_argument("--billing-module-source", default=DEFAULT_BILLING_MODULE_SOURCE,
                        help="Tệp APK Billing 9.1.0 cục bộ")
    return parser.parse_args(argv)


def configure_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv=None):
    configure_console()
    args = parse_args(argv)
    store = StateStore(args.state)
    try:
        with FridaBridge(timeout=args.timeout, frida_port=args.frida_port,
                         billing_module=args.billing_module,
                         billing_module_source=args.billing_module_source) as bridge:
            if args.stage == STAGE_INSPECT:
                print("=== ProductDetails / Offers ===")
                print_offers(bridge.query(products_for_query(STAGE_INSPECT)))
                print("\n=== Gói đăng ký hiện có (Purchases) ===")
                print_purchases(bridge.verify())
                return 0
            controller = StageController(
                bridge, store,
                lambda message, completed: listen_checkout(message, bridge.device, completed),
                verify_retries=180, retry_delay=1, allow_deferred=True,
            )
            if args.stage == STAGE_AUTO:
                controller.run_auto()
            else:
                controller.run(args.stage)
            print("Giai đoạn này đã được đối chiếu và lưu lại. Tệp trạng thái: %s" % store.path.resolve())
            return 0
    except UserAborted as exc:
        print("Đã dừng: %s" % exc)
        return 2
    except (OfferSelectionError, StateError, RuntimeError) as exc:
        print("Lỗi: %s" % exc)
        return 1
    except KeyboardInterrupt:
        print("Người dùng đã ngắt thao tác.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
