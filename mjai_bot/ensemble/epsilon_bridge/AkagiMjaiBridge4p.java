package com.epsilon.reviewer;

import com.epsilon.client.riichi.MjaiRoundState;
import com.epsilon.core.Action;
import com.epsilon.core.GameState;
import com.epsilon.core.Hand;
import com.epsilon.core.Meld;
import com.epsilon.core.PublicObservation;
import com.epsilon.core.Tile;
import com.epsilon.core.TurnEvent;
import com.epsilon.engine.ActionGenerator;
import com.epsilon.engine.EngineActionBuffer;
import com.epsilon.engine.PostCallDiscards;
import com.epsilon.spi.ReviewEvaluation;
import com.epsilon.spi.ReviewPolicy;
import com.epsilon.spi.ReviewPolicyProvider;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.ServiceLoader;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Local-only 4P MJAI observer built against the official Epsilon v760 runtime. */
public final class AkagiMjaiBridge4p {
  private final ExecutorService loader = Executors.newSingleThreadExecutor(r -> {
    Thread thread = new Thread(r, "epsilon-4p-policy-loader");
    thread.setDaemon(true);
    return thread;
  });
  private final ActionGenerator actionGenerator = new ActionGenerator();
  private final Map<String, String> options = new HashMap<>();
  private int seat = initialSeat();
  private MjaiRoundState game;
  private CompletableFuture<ReviewPolicy> policyFuture;
  private boolean ended;

  private AkagiMjaiBridge4p() {
    readSettings();
  }

  public static void main(String[] args) throws Exception {
    java.io.PrintStream protocolOut = System.out;
    System.setOut(System.err); // Route ordinary System.out diagnostics to stderr; protocolOut stays dedicated.
    AkagiMjaiBridge4p bridge = new AkagiMjaiBridge4p();
    try (BufferedReader input = new BufferedReader(
        new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
      String line;
      while ((line = input.readLine()) != null) {
        if (line.isBlank()) continue;
        JsonObject reply;
        try {
          JsonArray batch = JsonParser.parseString(line).getAsJsonArray();
          bridge.apply(batch);
          reply = bridge.suggestion(batch);
        } catch (Throwable failure) {
          System.err.println("[epsilon-4p] " + failure.getClass().getSimpleName() + ": " + failure.getMessage());
          bridge.game = null;
          reply = none();
        }
        protocolOut.println(reply);
        protocolOut.flush();
        if (bridge.ended) break;
      }
    } finally {
      bridge.close();
    }
  }

  private static int initialSeat() {
    String env = System.getenv("AKAGI_PLAYER_ID");
    if (env != null) {
      try { return Integer.parseInt(env); } catch (NumberFormatException ignored) {}
    }
    return 0;
  }

  private void readSettings() {
    String model = Path.of("models", "epsilon", "models", "4p").toString();
    options.put("checkpoint", model);
    options.put("device", "cpu");
    String configPath = System.getenv("AKAGI_BOT_CONFIG");
    if (configPath == null || configPath.isBlank()) return;
    try {
      JsonObject config = JsonParser.parseString(Files.readString(Path.of(configPath))).getAsJsonObject();
      if (config.has("epsilon_model_4p")) {
        String configured = config.get("epsilon_model_4p").getAsString().trim();
        if (!configured.isEmpty()) options.put("checkpoint", configured);
      }
      if (config.has("epsilon_device")) {
        String configured = config.get("epsilon_device").getAsString().trim();
        if (!configured.isEmpty()) options.put("device", configured);
      }
    } catch (Exception failure) {
      System.err.println("[epsilon-4p] cannot read Akagi settings: " + failure.getMessage());
    }
  }

  private void apply(JsonArray batch) {
    JsonArray encoded = new JsonArray();
    for (JsonElement element : batch) {
      JsonObject event = element.getAsJsonObject();
      String type = event.get("type").getAsString();
      if (type.equals("start_game")) {
        if (event.has("id")) seat = event.get("id").getAsInt();
        if (seat < 0 || seat >= GameState.NUM_PLAYERS) {
          throw new IllegalArgumentException("Invalid 4P player seat: " + seat);
        }
        if (game == null) game = new MjaiRoundState(seat);
      } else if (type.equals("start_kyoku") && game == null) {
        game = new MjaiRoundState(seat);
      } else if (type.equals("end_game")) {
        ended = true;
      }
      if (!type.equals("start_game") && !type.equals("end_game")) {
        encoded.add(event.toString());
      }
    }
    if (game != null && !encoded.isEmpty()) {
      game.apply(encoded);
      if (game.roundNumber() > 0) loadPolicyAsync();
    }
  }

  private void loadPolicyAsync() {
    if (policyFuture != null) return;
    Path checkpoint = Path.of(options.get("checkpoint"));
    if (!Files.isDirectory(checkpoint) || !Files.isRegularFile(checkpoint.resolve("policy.json"))) {
      System.err.println("[epsilon-4p] snapshot not found: " + checkpoint);
      return;
    }
    policyFuture = CompletableFuture.supplyAsync(() -> {
      ReviewPolicyProvider provider = ServiceLoader.load(ReviewPolicyProvider.class).stream()
          .map(ServiceLoader.Provider::get)
          .filter(candidate -> candidate.seriesId().equals("epsilon-prism"))
          .findFirst()
          .orElseThrow(() -> new IllegalStateException("Epsilon Prism review provider is missing"));
      ReviewPolicy policy = provider.openReview(
          checkpoint, Map.of("device", options.get("device"), "temperature", "0.002"));
      System.err.println("[epsilon-4p] loaded Epsilon-Prism v760 from " + checkpoint);
      return policy;
    }, loader);
  }

  private JsonObject suggestion(JsonArray batch) {
    if (ended || game == null || game.roundNumber() == 0 || policyFuture == null) {
      return none();
    }
    try {
      ReviewPolicy policy = policyFuture.get(10, java.util.concurrent.TimeUnit.SECONDS);
      if (policy == null) return none();
      JsonObject last = batch.isEmpty() ? new JsonObject() : batch.get(batch.size() - 1).getAsJsonObject();
      String lastType = last.has("type") ? last.get("type").getAsString() : "";
      int actor = last.has("actor") ? last.get("actor").getAsInt() : -1;
      GameState state = game.round().state();
      EngineActionBuffer legal = new EngineActionBuffer();

      if ((lastType.equals("chi") || lastType.equals("pon")) && actor == seat) {
        Hand hand = state.hand(seat);
        if (hand.meldCount() == 0) return none();
        PostCallDiscards.generateInto(hand, hand.meld(hand.meldCount() - 1), legal);
      } else if (lastType.equals("tsumo") && actor == seat
          && state.getTurnEvent() instanceof TurnEvent.Draw draw) {
        actionGenerator.generateTurnActionsInto(legal, state, seat, draw);
      } else if ((lastType.equals("dahai") || lastType.equals("ankan") || lastType.equals("kakan"))
          && actor != seat && state.getTurnEvent() instanceof TurnEvent.ResponseSource source) {
        actionGenerator.generateResponseActionsInto(legal, state, seat, source);
      } else {
        return none();
      }
      if (legal.isEmpty()) return none();

      ReviewEvaluation evaluation = policy.evaluate(new PublicObservation(state, seat), legal);
      float[] values = evaluation.values();
      float[] probabilities = evaluation.probabilities();
      int best = 0;
      for (int i = 1; i < legal.size(); i++) {
        float current = values == null ? probabilities[i] : values[i];
        float selected = values == null ? probabilities[best] : values[best];
        if (current > selected) best = i;
      }
      return format(legal.get(best), probabilities[best], state.getTurnEvent(), state.hand(seat));
    } catch (java.util.concurrent.TimeoutException failure) {
      System.err.println("[epsilon-4p] timed out waiting for Prism policy");
      return none();
    } catch (InterruptedException failure) {
      Thread.currentThread().interrupt();
      System.err.println("[epsilon-4p] interrupted while waiting for Prism policy");
      return none();
    } catch (Exception failure) {
      failure.printStackTrace(System.err);
      return none();
    }
  }

  private JsonObject format(Action action, float probability, TurnEvent turnEvent, Hand hand) {
    String type = wireType(action.type());
    JsonObject response = new JsonObject();
    response.addProperty("type", type);
    JsonObject meta = new JsonObject();
    JsonObject show = new JsonObject();
    show.addProperty("title", "Epsilon-Prism v760 - Top 1");
    JsonArray items = new JsonArray();
    JsonObject item = new JsonObject();
    item.addProperty("label", label(action, turnEvent, hand));
    item.addProperty("value", String.format(Locale.ROOT, "%.1f%%", probability * 100.0));
    item.addProperty("prob", probability);
    item.addProperty("type", type);
    JsonArray tiles = tilesFor(action, turnEvent, hand);
    if (!tiles.isEmpty()) item.add("pais", tiles);
    if (turnEvent instanceof TurnEvent.ResponseSource source
        && (action.type().isCall() || action.type() == Action.Type.RON_AGARI)) {
      item.addProperty("target", source.player());
      response.addProperty("target", source.player());
    }
    items.add(item);
    show.add("items", items);
    meta.add("show", show);
    response.add("meta", meta);
    return response;
  }

  private JsonArray tilesFor(Action action, TurnEvent turnEvent, Hand hand) {
    JsonArray result = new JsonArray();
    TurnEvent.ResponseSource source =
        turnEvent instanceof TurnEvent.ResponseSource value ? value : null;
    switch (action.type()) {
      case DAHAI, RIICHI_DAHAI ->
          result.add(tile(action.tileType(), action.usesAkaTileFromHand()));
      case CHI -> {
        int[] chi = action.chiTileTypes();
        for (int type : chi) {
          boolean red = source != null && type == source.tileType() && source.isAkaTile();
          if (!red && source != null && type != source.tileType()
              && Tile.canBeAka(type) && action.usesAkaTileFromHand()) red = true;
          result.add(tile(type, red));
        }
      }
      case PON -> {
        int type = action.tileType();
        int redCopies = (source != null && source.isAkaTile() ? 1 : 0)
            + (action.usesAkaTileFromHand() ? 1 : 0);
        for (int i = 0; i < 3; i++) result.add(tile(type, redCopies-- > 0));
      }
      case DAIMINKAN -> {
        int type = action.tileType();
        int redCopies = (source != null && source.isAkaTile() ? 1 : 0)
            + (hand.hasAkaTile(type) ? 1 : 0);
        for (int i = 0; i < 4; i++) result.add(tile(type, redCopies-- > 0));
      }
      case ANKAN -> {
        int type = action.tileType();
        boolean red = hand.hasAkaTile(type);
        for (int i = 0; i < 4; i++) result.add(tile(type, red && i == 0));
      }
      case KAKAN -> {
        int type = action.tileType();
        Meld pon = null;
        for (int i = 0; i < hand.meldCount(); i++) {
          Meld candidate = hand.meld(i);
          if (candidate.type() == Meld.Type.PON && candidate.baseTileType() == type) {
            pon = candidate;
            break;
          }
        }
        boolean oldRed = pon != null && pon.containsAkaTile();
        for (int i = 0; i < 3; i++) result.add(tile(type, oldRed && i == 0));
        result.add(tile(type, hand.hasAkaTile(type)));
      }
      case RON_AGARI -> {
        if (source != null) result.add(tile(source.tileType(), source.isAkaTile()));
      }
      default -> { }
    }
    return result;
  }

  private String label(Action action, TurnEvent turnEvent, Hand hand) {
    String tile = action.tileType() >= 0 ? tile(action.tileType(), action.usesAkaTileFromHand()) : "";
    return switch (action.type()) {
      case DAHAI -> "Discard " + tile;
      case RIICHI_DAHAI -> "Riichi - discard " + tile;
      case TSUMO_AGARI -> "Tsumo";
      case RON_AGARI -> "Ron";
      case CHI -> "Chi " + String.join(" ", strings(tilesFor(action, turnEvent, hand)));
      case PON -> "Pon " + tile;
      case DAIMINKAN -> "Open kan " + String.join(" ", strings(tilesFor(action, turnEvent, hand)));
      case ANKAN -> "Closed kan " + String.join(" ", strings(tilesFor(action, turnEvent, hand)));
      case KAKAN -> "Added kan " + String.join(" ", strings(tilesFor(action, turnEvent, hand)));
      case PASS -> "Pass";
      case KYUSHU_KYUHAI -> "Nine terminals";
    };
  }

  private List<String> strings(JsonArray values) {
    List<String> result = new ArrayList<>();
    for (JsonElement value : values) result.add(value.getAsString());
    return result;
  }

  private String wireType(Action.Type type) {
    return switch (type) {
      case DAHAI -> "dahai";
      case RIICHI_DAHAI -> "reach_dahai";
      case TSUMO_AGARI -> "tsumo";
      case RON_AGARI -> "hora";
      case CHI -> "chi";
      case PON -> "pon";
      case DAIMINKAN -> "daiminkan";
      case ANKAN -> "ankan";
      case KAKAN -> "kakan";
      case PASS -> "none";
      case KYUSHU_KYUHAI -> "ryukyoku";
    };
  }

  private String tile(int type, boolean red) {
    if (type >= 27) {
      String[] honors = {"E", "S", "W", "N", "P", "F", "C"};
      return honors[type - 27];
    }
    String name = Integer.toString(type % 9 + 1) + "mps".charAt(type / 9);
    return red && Tile.canBeAka(type) ? name + "r" : name;
  }

  private static JsonObject none() {
    JsonObject result = new JsonObject();
    result.addProperty("type", "none");
    return result;
  }

  private void close() {
    if (policyFuture != null && policyFuture.isDone() && !policyFuture.isCompletedExceptionally()) {
      ReviewPolicy policy = policyFuture.getNow(null);
      if (policy != null) policy.close();
    } else if (policyFuture != null) {
      policyFuture.cancel(true);
    }
    loader.shutdownNow();
  }
}
