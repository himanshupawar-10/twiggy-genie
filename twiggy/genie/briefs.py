"""Short text versions of tool results and tool calls. Less to read means a faster, cheaper, more focused model."""

import json


def _dish(d: dict) -> str:
    kind = "jain" if d["jain_friendly"] and d["veg_type"] == "veg" else d["veg_type"]
    contains = ", ".join(d["allergens"]) or "no listed allergens"
    text = (f"{d['dish_id']} {d['name']} | ₹{d['price']} | {kind} | spice {d['spice_level']}/5 | {d['rating']}★ | "
            f"{d['eta_minutes']} min | {contains}")
    if d.get("blocked_because"):
        text += f" | BLOCKED: {', '.join(d['blocked_because'])}"
    return text


def _restaurant(r: dict) -> str:
    return f"{r['restaurant_id']} {r['name']} ({r['cuisine']}, {r['rating']}★, {r['distance_km']} km)"


def _cart(c: dict) -> str:
    if not c["items"]:
        return "The cart is empty."
    lines = [f"Cart from {c['restaurant_name']} ({c['restaurant_id']}):"]
    lines += [f"{i['quantity']} x {i['dish_id']} {i['name']} at ₹{i['price']} = ₹{i['line_total']}"
              + (f" (for {i['for_person']})" if i["for_person"] else "") for i in c["items"]]
    lines.append(f"Total ₹{c['total']}, arrives in about {c['eta_minutes']} min")
    if c["price_limit"]:
        lines.append(f"Limit for this order: ₹{c['price_limit']}")
    return "\n".join(lines + [f"Warning: {w}" for w in c["warnings"]])


def _order(o: dict) -> str:
    items = ", ".join(f"{i['quantity']} x {i['name']} ({i['dish_id']})" for i in o["items"])
    cancel = "can still be cancelled" if o["can_cancel"] else "can no longer be cancelled"
    return f"{o['order_id']}: {o['status']}, {items} from {o['restaurant_name']}, ₹{o['total']}, {cancel}"


def brief_result(tool: str, r: dict) -> str:
    match tool:
        case "search_restaurants":
            lines = [f"{r['total_matching_dishes']} safe dishes match. {r['hidden_as_unsafe']} hidden as unsafe."]
            for place in r["restaurants"]:
                lines += [_restaurant(place)] + ["  " + _dish(d) for d in place["matching_dishes"]]
            lines += [f"Closest: {_dish(d)} | at {d['restaurant_name']} | {d['different']}" for d in r["closest"]]
            if r["also_here"]:
                lines.append(f"Dishes here that meet the other conditions: {', '.join(r['also_here'])}")
            return "\n".join(lines + r["notes"])
        case "get_menu":
            return "\n".join([_restaurant(r["restaurant"])] + ["  " + _dish(d) for d in r["dishes"]] + r["notes"])
        case "view_cart":
            return _cart(r)
        case "add_to_cart" | "update_cart_item":
            return _cart(r) + "\nThe user has not seen this yet. Next, unless more dishes are needed: preview_order."
        case "preview_order":
            to = r["deliver_to"]
            return (f"{_cart(r['cart'])}\nDeliver to {to['label']}: {to['line']}, {to['city']}\n"
                    f"confirmation_id: {r['confirmation_id']}\n{r['next_step']}")
        case "place_order" | "track_order" | "cancel_order":
            return _order(r)
        case "get_order_history":
            usual = r["usual"]
            return "\n".join([_order(o) for o in r["orders"]] or ["No past orders."]) + (
                f"\nUsual: {usual['dish_id']} {usual['name']} from {usual['restaurant_name']}, "
                f"ordered {usual['times_ordered']} times" if usual else "")
    return json.dumps(r, ensure_ascii=False)


def label(tool: str, a: dict) -> str:
    """What the user sees while a tool runs."""
    match tool:
        case "search_restaurants":
            details = [
                (a.get("veg_only"), "veg"),
                (a.get("diet"), a.get("diet")),
                (a.get("min_spice"), f"spice {a.get('min_spice')}+"),
                (a.get("max_spice") is not None, f"spice up to {a.get('max_spice')}"),
                (a.get("max_price"), f"up to ₹{a.get('max_price')}"),
                (a.get("max_eta_minutes"), f"within {a.get('max_eta_minutes')} min"),
            ]
            parts = [a.get("query") or a.get("cuisine") or "dishes", *(text for given, text in details if given)]
            parts += [f"no {x}" for x in a.get("avoid_allergens") or []]
            return "Searching: " + ", ".join(parts)
        case "update_cart_item":
            if a.get("quantity") == 0:
                return "Removing a dish"
            return "Swapping a dish" if a.get("swap_to_dish_id") else f"Changing quantity to {a.get('quantity')}"
        case "add_to_cart":
            return f"Adding {a.get('quantity', 1)} to the cart"
    return {"get_menu": "Reading the menu", "view_cart": "Checking the cart", "preview_order": "Preparing a preview",
            "place_order": "Placing the order", "track_order": "Checking the order", "cancel_order": "Cancelling",
            "get_my_profile": "Checking your profile", "get_order_history": "Looking at past orders",
            "start_group_order": "Making a link for friends"}.get(tool, tool)
