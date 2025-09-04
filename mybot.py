import logging
import random
import json
import sys
import pprint

# Make sure you have this library installed: pip install python-telegram-bot==13.7
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, ParseMode
from telegram.ext import (
    Updater,
    CommandHandler,
    CallbackQueryHandler,
    CallbackContext,
    Filters
)

# --- CONFIGURATION ---
BOT_TOKEN = "8095763590:AAHcdBSl0qI02KAwm0tRd_gRYmObdT0LmBc" 
ADMIN_IDS = [7199291793] 
TARGET_GROUP_ID = -1002311647112

# --- GAME PARAMETERS ---
REGISTRATION_SECONDS = 30
MIN_PLAYERS = 2
STARTING_CREDITS = 100
BID_INCREMENT = 5
RELATION_LABELS = ["Didi", "Bhabhi", "Sister", "Friend", "Aunt", "Boss", "Queen"]
ASSIGNMENT_AFK_SECONDS = 60

# --- DRESS POOL (IZZATS) ---
DRESS_POOL = { "Bra": 10, "Jeans": 15, "Swimsuit": 30, "Top": 15, "Bikini": 25, "Panty": 10 }

# --- LOGGING & DATA LOADING ---
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

try:
    with open('actress_data.json', 'r', encoding='utf-8') as f: actress_data = json.load(f)
    logger.info("Successfully loaded actress_data.json file!")
except FileNotFoundError: sys.exit("FATAL ERROR: actress_data.json not found!")
except json.JSONDecodeError: sys.exit("FATAL ERROR: Your actress_data.json file has a syntax error.")

# --- GLOBAL GAME STATE ---
game_state = {}

def reset_game_state():
    global game_state
    game_state = {
        "phase": "IDLE", "players": {}, "auction_list": [],
        "current_bid": {"actress_key": None, "amount": 0, "player_id": None, "message_id": None},
        "last_auction_winner": None, "assignment_turn_order": [],
        "assignment_finish_order": [], "current_assignment_player_id": None, 
        "turn_order": [], "current_turn_index": 0,
        "current_arena": {"actress_key": None, "owner_id": None, "attacker_id": None, 
                          "turn_message_id": None, "points": 0, "selected_dresses": []},
        "jobs": {}
    }
reset_game_state()

# --- HELPER FUNCTIONS ---
def is_admin(update: Update) -> bool: return update.effective_user.id in ADMIN_IDS

def escape_markdown(text: str) -> str:
    if not isinstance(text, str): return ""
    escape_chars = r'_*[]()~`>#+-=|{}.!'
    return ''.join(f'\\{char}' if char in escape_chars else char for char in text)

def get_player_name(user_id):
    player = game_state["players"].get(user_id, {})
    username = player.get('username', f"Player_{user_id}")
    return f"@{username}" if player.get('username') else f"Player_{user_id}"

def create_bid_buttons():
    buttons, current_bid_amount = [], game_state["current_bid"]["amount"]
    start_bid = current_bid_amount + BID_INCREMENT
    for i in range(2):
        row = [InlineKeyboardButton(str(bid_val), callback_data=f"bid:{bid_val}") for j in range(4) if (bid_val := start_bid + (i * 4 + j) * BID_INCREMENT) <= 100]
        if row: buttons.append(row)
    return InlineKeyboardMarkup(buttons)

# --- COMMANDS & CORE GAME FLOW ---
def start(update: Update, context: CallbackContext) -> None:
    update.message.reply_text("Welcome to the Actress Auction Game!\nType /join to enter the next auction.")

def join(update: Update, context: CallbackContext) -> None:
    user = update.effective_user
    if game_state["phase"] == "IDLE":
        game_state["phase"] = "REGISTRATION"
        game_state["players"][user.id] = {"username": user.username or user.first_name, "balance": STARTING_CREDITS, "actresses": {}, "knockouts": 0, "wardrobe": []}
        job = context.job_queue.run_once(registration_timer_callback, REGISTRATION_SECONDS, context=update.effective_chat.id)
        game_state["jobs"]["registration"] = job
        update.message.reply_text(f"✅ Registration has begun for {REGISTRATION_SECONDS} seconds.\n@{user.username or user.first_name} has joined! ({len(game_state['players'])} player so far)")
    elif game_state["phase"] == "REGISTRATION" and user.id not in game_state["players"]:
        game_state["players"][user.id] = {"username": user.username or user.first_name, "balance": STARTING_CREDITS, "actresses": {}, "knockouts": 0, "wardrobe": []}
        update.message.reply_text(f"@{user.username or user.first_name} has joined! ({len(game_state['players'])} players so far)")

def registration_timer_callback(context: CallbackContext) -> None:
    job = context.job
    chat_id = job.context if isinstance(job.context, int) else job.context.chat_id
    if len(game_state['players']) < MIN_PLAYERS:
        context.bot.send_message(chat_id, "❌ Not enough players. Auction cancelled.")
        reset_game_state()
    else:
        game_state["phase"] = "AUCTION_STARTING"
        context.bot.send_message(chat_id, f"✅ Registration closed! {len(game_state['players'])} players have joined.\nAuction begins in 10 seconds.")
        context.job_queue.run_once(start_auction_phase, 10, context=chat_id)

def start_auction_phase(context: CallbackContext) -> None:
    try:
        chat_id = context.job.context
        game_state["phase"] = "AUCTION"
        player_count = len(game_state['players'])
        available_keys = list(actress_data.keys())
        num_actresses = (player_count * 3) - 1
        num_to_auction = min(num_actresses, len(available_keys))
        if num_to_auction < 1:
            context.bot.send_message(chat_id, "⚠️ Not enough actresses available. Game cancelled.")
            reset_game_state()
            return
        game_state["auction_list"] = random.sample(available_keys, num_to_auction)
        context.bot.send_message(chat_id, escape_markdown("*The Auction Has Begun!*"), parse_mode=ParseMode.MARKDOWN_V2)
        send_next_actress(context)
    except Exception as e:
        logger.error(f"Error in start_auction_phase: {e}", exc_info=True)
        reset_game_state()

def send_next_actress(context: CallbackContext) -> None:
    chat_id = TARGET_GROUP_ID
    if not game_state["auction_list"]:
        logger.info("Auction finished.")
        raw_summary = "*Auction Results:*\n"
        any_sold = any(p["actresses"] for p in game_state["players"].values())
        if any_sold:
            for pid, pdata in game_state["players"].items():
                if pdata["actresses"]:
                    raw_summary += f"\n_{escape_markdown(get_player_name(pid))} won:_\n" + "".join([f"  - {actress_data[key]['name']}\n" for key in pdata["actresses"]])
        else: raw_summary += "\nNo actresses were sold."
        context.bot.send_message(chat_id, escape_markdown(raw_summary), parse_mode=ParseMode.MARKDOWN_V2)
        context.bot.send_message(chat_id, escape_markdown("\nNext: *Assignment Phase*."), parse_mode=ParseMode.MARKDOWN_V2)
        context.job_queue.run_once(start_assignment_phase, 5, context=chat_id)
        return

    actress_key = game_state["auction_list"].pop(0)
    actress = actress_data[actress_key]
    game_state["current_bid"] = {"actress_key": actress_key, "amount": 0, "player_id": None, "message_id": None}
    raw_caption = f"*{actress['name']}*\n\n_{random.choice(actress['auction_captions'])}_\n\nStarting bid: 5. Place your bids!"
    try:
        buttons = create_bid_buttons()
        msg = context.bot.send_photo(chat_id, random.choice(actress["alive_pics"]), caption=escape_markdown(raw_caption), parse_mode=ParseMode.MARKDOWN_V2, reply_markup=buttons)
        game_state["current_bid"]["message_id"] = msg.message_id
        game_state["jobs"]["bid"] = context.job_queue.run_once(bid_timer_callback, min((len(game_state["players"])*10)+5, 55), context={"chat_id": chat_id})
    except Exception as e:
        logger.error(f"Failed to send photo for {actress_key}: {e}")
        context.job_queue.run_once(send_next_actress, 3, context=chat_id)

def bid_timer_callback(context: CallbackContext) -> None:
    chat_id, bid_info = context.job.context["chat_id"], game_state["current_bid"]
    if bid_info.get("message_id"):
        try: context.bot.delete_message(chat_id, bid_info["message_id"])
        except Exception as e: logger.warning(f"Could not delete auction message: {e}")
    winner_id, actress_key = bid_info["player_id"], bid_info["actress_key"]
    actress_name = actress_data.get(actress_key, {}).get("name", "Unknown")
    if winner_id:
        game_state["last_auction_winner"] = winner_id
        game_state["players"][winner_id]["balance"] -= bid_info['amount']
        game_state["players"][winner_id]["actresses"][actress_key] = {"relation": None, "points": 0}
        raw_message = f"SOLD! 🔨\n\n*{actress_name}* goes to {get_player_name(winner_id)} for *{bid_info['amount']} crores*!"
    else:
        raw_message = f"No bids for *{actress_name}*. She goes unsold."
    context.bot.send_message(chat_id, escape_markdown(raw_message), parse_mode=ParseMode.MARKDOWN_V2)
    context.job_queue.run_once(send_next_actress, 5, context=chat_id)

# --- ROLE ASSIGNMENT PHASE ---
def start_assignment_phase(context: CallbackContext) -> None:
    logger.info("Starting role assignment.")
    game_state["phase"] = "ROLE_ASSIGNMENT"
    players_with_actresses = [pid for pid, pdata in game_state["players"].items() if pdata.get("actresses")]
    if not players_with_actresses:
        context.bot.send_message(TARGET_GROUP_ID, "No one won actresses. Game ending.")
        reset_game_state()
        return
    if game_state.get("last_auction_winner") in players_with_actresses:
        ordered_list = [game_state["last_auction_winner"]] + [p for p in players_with_actresses if p != game_state["last_auction_winner"]]
        game_state["assignment_turn_order"] = ordered_list
    else:
        random.shuffle(players_with_actresses)
        game_state["assignment_turn_order"] = players_with_actresses
    process_next_assignment_player(context)

def process_next_assignment_player(context: CallbackContext):
    if not game_state["assignment_turn_order"]:
        logger.info("All roles assigned.")
        context.bot.send_message(TARGET_GROUP_ID, escape_markdown("🎭 All roles assigned!"), parse_mode=ParseMode.MARKDOWN_V2)
        context.job_queue.run_once(start_izzat_distribution, 5, context=TARGET_GROUP_ID)
        return
    player_id = game_state["assignment_turn_order"][0]
    game_state["current_assignment_player_id"] = player_id
    raw_message = f"🎲 It's {get_player_name(player_id)}'s turn to assign roles."
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_message), parse_mode=ParseMode.MARKDOWN_V2)
    post_next_assignment_card_for_player(context)
    game_state["jobs"]["assignment_afk"] = context.job_queue.run_once(assignment_afk_callback, ASSIGNMENT_AFK_SECONDS, context=player_id)

def post_next_assignment_card_for_player(context: CallbackContext):
    player_id = game_state["current_assignment_player_id"]
    next_actress = next((k for k, i in game_state["players"][player_id]["actresses"].items() if i["relation"] is None), None)
    if next_actress:
        actress, owner = actress_data[next_actress], get_player_name(player_id)
        raw_caption = f"{owner}, please assign a role to *{actress['name']}*."
        kbd = []
        for i in range(0, len(RELATION_LABELS), 3):
            row = [InlineKeyboardButton(r, callback_data=f"assignrole:{next_actress}:{player_id}:{r}") for r in RELATION_LABELS[i:i+3]]
            kbd.append(row)
        kbd.append([InlineKeyboardButton("Done ✅", callback_data=f"assigndone:{next_actress}:{player_id}")])
        context.bot.send_photo(TARGET_GROUP_ID, random.choice(actress["alive_pics"]), caption=escape_markdown(raw_caption), reply_markup=InlineKeyboardMarkup(kbd), parse_mode=ParseMode.MARKDOWN_V2)
    else:
        finish_player_assignment(context)

def finish_player_assignment(context: CallbackContext):
    player_id = game_state["current_assignment_player_id"]
    if "assignment_afk" in game_state["jobs"]:
        try: game_state["jobs"]["assignment_afk"].schedule_removal()
        except: pass
    game_state["assignment_finish_order"].append(player_id)
    raw_summary = f"✅ {get_player_name(player_id)} finished assigning:\n" + "".join([f"  - {actress_data[k]['name']} → *{i['relation'] or 'Didi'}*\n" for k, i in game_state["players"][player_id]["actresses"].items()])
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_summary), parse_mode=ParseMode.MARKDOWN_V2)
    game_state["assignment_turn_order"].pop(0)
    game_state["current_assignment_player_id"] = None
    context.job_queue.run_once(process_next_assignment_player, 3)

def assignment_afk_callback(context: CallbackContext):
    player_id = context.job.context
    if player_id != game_state.get("current_assignment_player_id"): return
    logger.info(f"Player {player_id} AFK.")
    raw_message = f"⏰ {get_player_name(player_id)} took too long! Default roles assigned."
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_message), parse_mode=ParseMode.MARKDOWN_V2)
    finish_player_assignment(context)

# --- IZZAT & ARENA PHASE ---
def start_izzat_distribution(context: CallbackContext):
    logger.info("Starting Izzat Distribution.")
    game_state["phase"] = "ARENA_SETUP"
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown("🔥 *Distributing IZZATS (Dresses)...* 🔥"), parse_mode=ParseMode.MARKDOWN_V2)
    players_in_arena = [pid for pid, pdata in game_state["players"].items() if pdata.get("actresses")]
    for pid in players_in_arena:
        target, current = 90, 0
        while current < target:
            dress, points = random.choice(list(DRESS_POOL.items()))
            game_state["players"][pid]["wardrobe"].append((dress, points))
            current += points
    raw_announcement = "*🎒 Inventory Distributed:*\n" + "\n".join([f"\n_{escape_markdown(get_player_name(pid))}'s Wardrobe:_\n" + "\n".join([f"  - {d} ({p} pts)" for d, p in pdata["wardrobe"]]) for pid, pdata in game_state["players"].items() if pdata["wardrobe"]])
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_announcement), parse_mode=ParseMode.MARKDOWN_V2)
    raw_rules_text = "⚔️ *Arena Rules* ⚔️\nOn your turn, choose an actress and then select one or more dresses from your wardrobe. Used dresses are consumed.\nAn attacker will roll from 0-70. If *Attack Roll > Total Dress Points*, she is eliminated!"
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_rules_text), parse_mode=ParseMode.MARKDOWN_V2)
    game_state["turn_order"] = list(reversed(game_state["assignment_finish_order"]))
    game_state["current_turn_index"] = 0
    raw_order_text = "*Battle Order:*\n" + "\n".join(f"{i+1}. {escape_markdown(get_player_name(pid))}" for i, pid in enumerate(game_state["turn_order"]))
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_order_text), parse_mode=ParseMode.MARKDOWN_V2)
    context.job_queue.run_once(prompt_next_player_for_arena, 10)

def prompt_next_player_for_arena(context: CallbackContext):
    if check_for_winner(context): return

    # REBUILT TURN LOGIC
    turn_order = game_state["turn_order"]
    start_index = game_state["current_turn_index"]

    for i in range(len(turn_order)):
        current_index = (start_index + i) % len(turn_order)
        player_id = turn_order[current_index]
        player_data = game_state["players"][player_id]
        
        has_surviving_actresses = any(info.get("points") is not None for info in player_data["actresses"].values())
        has_dresses = bool(player_data["wardrobe"])

        if has_surviving_actresses and has_dresses:
            # This player is valid for a turn
            game_state["current_turn_index"] = current_index
            raw_text = f"It's your turn, {escape_markdown(get_player_name(player_id))}! Choose an actress to dress and send to the Arena:"
            buttons = [[InlineKeyboardButton(f"{actress_data[k]['name']} ({v['relation']})", callback_data=f"arena_chooseactress:{k}")] for k,v in player_data["actresses"].items() if v.get("points") is not None]
            msg = context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_text), reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.MARKDOWN_V2)
            game_state["current_arena"] = {"active_player_id": player_id, "turn_message_id": msg.message_id}
            return
        
        elif player_id in game_state["turn_order"]:
            # Player is unable to make a move, eliminate them
            raw_elim_reason = "has no more IZZAT (dresses) to offer" if has_surviving_actresses else "has no surviving contenders"
            raw_message = f"Oh no! {get_player_name(player_id)} is called but {raw_elim_reason}. They have been ELIMINATED from the game!"
            context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_message), parse_mode=ParseMode.MARKDOWN_V2)
            game_state["turn_order"].remove(player_id)
            # After removing, we let the loop continue with the adjusted list
            context.job_queue.run_once(prompt_next_player_for_arena, 3)
            return

    # If the loop completes, it means no one could make a move, which implies a draw or end of round.
    check_for_winner(context)
    
def check_for_winner(context: CallbackContext):
    survivors = []
    for pid, pdata in game_state["players"].items():
        if any(info.get("points") is not None for info in pdata["actresses"].values()):
            survivors.append(pid)
    if len(survivors) <= 1:
        raw_final_text = "🏆 *GAME OVER* 🏆\n\n"
        if survivors:
            winner_id = survivors[0]
            winner_data = game_state['players'][winner_id]
            last_actress = next(( (actress_data[k]['name'], v['relation']) for k,v in winner_data['actresses'].items() if v.get('points') is not None), ("Their collection", ""))
            raw_final_text += f"The last surviving actress is *{last_actress[0]}*!\n"
            raw_final_text += f"The Champion is {get_player_name(winner_id)} with their *{last_actress[1]}*, *{last_actress[0]}*!\n\n"
        else: raw_final_text += "All actresses have been eliminated! The game is a draw.\n\n"
        raw_final_text += "*Final Leaderboard:*\n"
        for pid, pdata in game_state["players"].items():
            raw_final_text += f"{get_player_name(pid)}: Knockouts: {pdata['knockouts']}, Crores: {pdata['balance']}\n"
        context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_final_text), parse_mode=ParseMode.MARKDOWN_V2)
        reset_game_state()
        return True
    return False

# --- BUTTON PRESS HANDLERS ---
def button_press_callback(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    uid = query.from_user.id
    data = query.data
    parts = data.split(":")
    prefix = parts[0]

    if prefix == "bid": handle_bid(query, uid, parts)
    elif prefix == "assignrole": handle_assign_role(query, context, parts)
    elif prefix == "assigndone": handle_assign_done(query, context, parts)
    elif prefix == "arena_chooseactress": handle_arena_choice(query, parts)
    elif prefix == "arena_choosedress": handle_arena_dress_choice(query, parts)
    elif prefix == "arena_confirmdress": handle_arena_dress_confirm(query, context, parts)
    elif prefix == "arena_attack": handle_arena_attack(query, context, parts)

def handle_bid(query, user_id, parts):
    query.answer()
    if game_state["phase"] != "AUCTION" or user_id not in game_state["players"]: return
    bid_amount = int(parts[1])
    if bid_amount > game_state["players"][user_id]["balance"]: return query.answer("Not enough crores.", show_alert=True)
    if bid_amount <= game_state["current_bid"]["amount"]: return query.answer("Bid must be higher.", show_alert=True)
    game_state["current_bid"].update({"amount": bid_amount, "player_id": user_id})
    actress_key, player_name = game_state["current_bid"]["actress_key"], get_player_name(user_id)
    raw_caption = f"*{actress_data[actress_key]['name']}*\n\n_{random.choice(actress_data[actress_key]['auction_captions'])}_\n\nCurrent Bid: *{bid_amount}* by {escape_markdown(player_name)}"
    try:
        query.edit_message_caption(caption=escape_markdown(raw_caption), parse_mode=ParseMode.MARKDOWN_V2, reply_markup=create_bid_buttons())
        query.answer("Your bid has been placed!")
    except Exception as e:
        if "Message is not modified" not in str(e): logger.warning(f"Edit caption failed: {e}")

def handle_assign_role(query, context, parts):
    _, actress_key, owner_id, role = parts
    owner_id = int(owner_id)
    if query.from_user.id != owner_id: return query.answer("This is not your actress!", show_alert=True)
    if owner_id != game_state.get("current_assignment_player_id"): return query.answer("It is not your turn!", show_alert=True)
    query.answer(f"Role set to {role}")
    game_state["players"][owner_id]["actresses"][actress_key]["relation"] = role
    if "assignment_afk" in game_state["jobs"]:
        try: game_state["jobs"]["assignment_afk"].schedule_removal()
        except: pass
    job = context.job_queue.run_once(assignment_afk_callback, ASSIGNMENT_AFK_SECONDS, context=owner_id)
    game_state["jobs"]["assignment_afk"] = job
    owner_name, actress_name = get_player_name(owner_id), actress_data[actress_key]['name']
    raw_caption = f"{owner_name}, you have assigned the role of *{role}* to *{actress_name}*.\nClick 'Done ✅' to confirm."
    query.edit_message_caption(caption=escape_markdown(raw_caption), reply_markup=query.message.reply_markup, parse_mode=ParseMode.MARKDOWN_V2)

def handle_assign_done(query, context, parts):
    _, actress_key, owner_id = parts
    owner_id = int(owner_id)
    if query.from_user.id != owner_id: return query.answer("This is not your actress!", show_alert=True)
    if owner_id != game_state.get("current_assignment_player_id"): return query.answer("It is not your turn!", show_alert=True)
    actress_info = game_state["players"][owner_id]["actresses"][actress_key]
    if not actress_info.get("relation"):
        actress_info["relation"] = "Didi"
        query.answer("Defaulting to 'Didi'. Assignment complete!")
    else: query.answer("Assignment complete!")
    owner_name, actress_name, final_relation = get_player_name(owner_id), actress_data[actress_key]['name'], actress_info["relation"]
    raw_final_text = f"✅ Assignment Confirmed by {owner_name}\n*{actress_name}* is now their *{final_relation}*."
    query.edit_message_caption(caption=escape_markdown(raw_final_text), parse_mode=ParseMode.MARKDOWN_V2, reply_markup=None)
    post_next_assignment_card_for_player(context)

def handle_arena_choice(query, parts):
    owner_id = query.from_user.id
    if owner_id != game_state["current_arena"].get("active_player_id"): return query.answer("It's not your turn!", show_alert=True)
    query.answer()
    actress_key = parts[1]
    game_state["current_arena"]["actress_key"] = actress_key
    game_state["current_arena"]["selected_dresses"] = []
    wardrobe = game_state["players"][owner_id]["wardrobe"]
    raw_text = f"{get_player_name(owner_id)} is dressing *{actress_data[actress_key]['name']}*.\nSelect one or more dresses from your wardrobe:\n\n*Selected Total: 0 DP*"
    buttons = [[InlineKeyboardButton(f"{dress} ({pts} pts)", callback_data=f"arena_choosedress:{actress_key}:{i}")] for i, (dress, pts) in enumerate(wardrobe)]
    buttons.append([InlineKeyboardButton("Confirm Dress ✅", callback_data=f"arena_confirmdress:{actress_key}")])
    query.edit_message_text(escape_markdown(raw_text), reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.MARKDOWN_V2)

def handle_arena_dress_choice(query, parts):
    owner_id = query.from_user.id
    if owner_id != game_state["current_arena"].get("active_player_id"): return query.answer("It isn't your turn!", show_alert=True)
    _, actress_key, dress_index_str = parts
    dress_index = int(dress_index_str)
    if dress_index in game_state["current_arena"]["selected_dresses"]:
        game_state["current_arena"]["selected_dresses"].remove(dress_index)
        query.answer("Dress unselected.")
    else:
        game_state["current_arena"]["selected_dresses"].append(dress_index)
        query.answer("Dress selected!")
    wardrobe, selected_indices = game_state["players"][owner_id]["wardrobe"], game_state["current_arena"]["selected_dresses"]
    total_points = sum(wardrobe[i][1] for i in selected_indices)
    raw_text = f"{get_player_name(owner_id)} is dressing *{actress_data[actress_key]['name']}*.\nSelect one or more dresses:\n\n*Selected Total: {total_points} DP*"
    buttons = [[InlineKeyboardButton(f"{'✅ ' if i in selected_indices else ''}{dress} ({pts} pts)", callback_data=f"arena_choosedress:{actress_key}:{i}")] for i, (dress, pts) in enumerate(wardrobe)]
    buttons.append([InlineKeyboardButton("Confirm Dress ✅", callback_data=f"arena_confirmdress:{actress_key}")])
    query.edit_message_text(escape_markdown(raw_text), reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.MARKDOWN_V2)

def handle_arena_dress_confirm(query, context, parts):
    owner_id = query.from_user.id
    if owner_id != game_state["current_arena"].get("active_player_id"): return query.answer("It isn't your turn!", show_alert=True)
    actress_key, selected_indices = parts[1], sorted(game_state["current_arena"]["selected_dresses"], reverse=True)
    if not selected_indices: return query.answer("You must select at least one dress!", show_alert=True)
    total_points = sum(game_state["players"][owner_id]["wardrobe"][i][1] for i in selected_indices)
    for index in selected_indices: game_state["players"][owner_id]["wardrobe"].pop(index)
    game_state["players"][owner_id]["actresses"][actress_key]["points"] = total_points
    game_state["current_arena"]["points"] = total_points
    game_state["current_arena"]["owner_id"] = owner_id
    raw_confirmation = f"✅ {get_player_name(owner_id)} has dressed *{actress_data[actress_key]['name']}* with a total of *{total_points} DP*!"
    query.edit_message_text(escape_markdown(raw_confirmation), parse_mode=ParseMode.MARKDOWN_V2)
    raw_countdown_text = f"Attacks will be available in 5 seconds..."
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_countdown_text), parse_mode=ParseMode.MARKDOWN_V2)
    context.job_queue.run_once(post_attack_button, 5)

def post_attack_button(context: CallbackContext):
    owner_id, actress_key = game_state["current_arena"]["owner_id"], game_state["current_arena"]["actress_key"]
    points = game_state["current_arena"]["points"]
    actress, relation = actress_data[actress_key], game_state['players'][owner_id]['actresses'][actress_key]['relation']
    player_name = get_player_name(owner_id)
    raw_caption = f"{player_name} ne apni *{relation}*, *{actress['name']}* ko market bheja hai... ({points} DP)!"
    buttons = [[InlineKeyboardButton("ATTACK ⚔️", callback_data=f"arena_attack:{actress_key}")]]
    context.bot.send_photo(TARGET_GROUP_ID, random.choice(actress['alive_pics']), caption=escape_markdown(raw_caption), reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.MARKDOWN_V2)

def handle_arena_attack(query, context, parts):
    attacker_id, arena_info = query.from_user.id, game_state["current_arena"]
    owner_id, actress_key = arena_info["owner_id"], arena_info["actress_key"]
    if attacker_id == owner_id: return query.answer("You cannot attack your own actress!", show_alert=True)
    if arena_info.get("attacker_id"): return query.answer()
    query.answer("You are the attacker!")
    game_state["current_arena"]["attacker_id"] = attacker_id
    query.edit_message_reply_markup(reply_markup=None)
    defense_points, attack_roll = arena_info["points"], random.randint(0, 70)
    actress_name = actress_data[actress_key]['name']
    raw_result_text = f"{get_player_name(attacker_id)} attacks {get_player_name(owner_id)}'s *{actress_name}*!\nAttack Roll: *{attack_roll}* vs Defense: *{defense_points}*"
    context.bot.send_message(TARGET_GROUP_ID, escape_markdown(raw_result_text), parse_mode=ParseMode.MARKDOWN_V2)
    
    # Instant result
    if attack_roll > defense_points:
        game_state["players"][owner_id]["actresses"][actress_key]["points"] = None
        game_state["players"][attacker_id]["knockouts"] += 1
        player_name, relation_name = get_player_name(owner_id), game_state["players"][owner_id]["actresses"][actress_key]["relation"]
        raw_elimination_text = f"AH AH AAH C#UD GYI, C#UD GYI C#UD GYI {escape_markdown(player_name)} KI {escape_markdown(relation_name)} C#UD GYI"
        ko_photo = random.choice(actress_data[actress_key]['knocked_out_pics'])
        context.bot.send_photo(TARGET_GROUP_ID, ko_photo, caption=raw_elimination_text)
    else:
        raw_elimination_text = f"💥 *FAIL*! {actress_name} *SURVIVES* the attack!"
        alive_photo = random.choice(actress_data[actress_key]['alive_pics'])
        context.bot.send_photo(TARGET_GROUP_ID, alive_photo, caption=escape_markdown(raw_elimination_text), parse_mode=ParseMode.MARKDOWN_V2)
    
    context.job_queue.run_once(prompt_next_player_for_arena, 7)

# --- ADMIN COMMANDS ---
def truncate(update: Update, context: CallbackContext) -> None:
    if not is_admin(update): return update.message.reply_text("You are not authorized.")
    for job in context.job_queue.jobs():
        try: job.schedule_removal()
        except: pass
    reset_game_state()
    update.message.reply_text("🚨 ADMIN: Game state reset. Type /join to start.")

def force_start(update: Update, context: CallbackContext) -> None:
    if not is_admin(update): return update.message.reply_text("You are not authorized.")
    if game_state["phase"] == "REGISTRATION":
        logger.info(f"Admin {update.effective_user.id} is forcing the start.")
        if "registration" in game_state["jobs"]:
            try: game_state["jobs"]["registration"].schedule_removal()
            except: pass
        # Use context from the update to pass chat_id
        mock_job = context.job_queue.run_once(lambda: None, 0, context=update.effective_chat.id).job
        registration_timer_callback(mock_job)
        update.message.reply_text("🚨 ADMIN: Forcing auction to start...")
    else:
        update.message.reply_text("This command only works during the REGISTRATION phase.")

def status(update: Update, context: CallbackContext) -> None:
    if not is_admin(update): return update.message.reply_text("You are not authorized.")
    status_text = f"<pre>{pprint.pformat(game_state)}</pre>"
    update.message.reply_html(status_text)

# --- MAIN FUNCTION ---
def main() -> None:
    updater = Updater(BOT_TOKEN, use_context=True)
    dispatcher = updater.dispatcher
    dispatcher.add_handler(CommandHandler("start", start))
    dispatcher.add_handler(CommandHandler("join", join, filters=Filters.chat(chat_id=TARGET_GROUP_ID)))
    dispatcher.add_handler(CommandHandler("truncate", truncate, filters=Filters.chat(chat_id=TARGET_GROUP_ID)))
    dispatcher.add_handler(CommandHandler("force_start", force_start, filters=Filters.chat(chat_id=TARGET_GROUP_ID)))
    dispatcher.add_handler(CommandHandler("status", status, filters=Filters.chat(chat_id=TARGET_GROUP_ID)))
    dispatcher.add_handler(CallbackQueryHandler(button_press_callback))
    updater.start_polling()
    logger.info("Bot started and is polling for updates...")
    updater.idle()

if __name__ == '__main__':
    main()

