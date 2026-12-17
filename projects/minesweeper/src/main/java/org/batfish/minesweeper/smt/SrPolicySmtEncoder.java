package org.batfish.minesweeper.smt;

import com.microsoft.z3.ArithExpr;
import com.microsoft.z3.BoolExpr;
import com.microsoft.z3.Context;
import com.microsoft.z3.Expr;
import com.microsoft.z3.Solver;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import javax.annotation.Nullable;
import org.batfish.datamodel.Configuration;
import org.batfish.datamodel.Prefix;
import org.batfish.datamodel.sr.SegmentRoutingConfig;
import org.batfish.datamodel.sr.SegmentRoutingVrfConfig;
import org.batfish.datamodel.sr.SrCandidatePath;
import org.batfish.datamodel.sr.SrPolicy;
import org.batfish.datamodel.sr.SrPolicyEndpoint;
import org.batfish.datamodel.sr.SrSegment;
import org.batfish.datamodel.sr.SrSegmentList;
import org.batfish.datamodel.sr.SrSidBinding;
import org.batfish.datamodel.sr.SrSidBindingKey;
import org.batfish.datamodel.sr.SrSidValue;
import org.batfish.minesweeper.GraphEdge;

/** Encodes parsed SR policies and exposes their forwarding contribution to the main SMT slice. */
final class SrPolicySmtEncoder {

  static final class SliceEncoding {
    private final Map<String, Map<GraphEdge, List<BoolExpr>>> _headendForwarding =
        new LinkedHashMap<>();
    private final Map<String, Map<GraphEdge, List<BoolExpr>>> _transitForwarding =
        new LinkedHashMap<>();
    private final Map<String, List<BoolExpr>> _headendActive = new LinkedHashMap<>();

    private void addHeadendForwarding(String router, GraphEdge edge, BoolExpr selectedForwarding) {
      _headendForwarding
          .computeIfAbsent(router, unused -> new LinkedHashMap<>())
          .computeIfAbsent(edge, unused -> new ArrayList<>())
          .add(selectedForwarding);
    }

    private void addTransitForwarding(String router, GraphEdge edge, BoolExpr selectedForwarding) {
      _transitForwarding
          .computeIfAbsent(router, unused -> new LinkedHashMap<>())
          .computeIfAbsent(edge, unused -> new ArrayList<>())
          .add(selectedForwarding);
    }

    private void addHeadendActive(String router, BoolExpr selected) {
      _headendActive.computeIfAbsent(router, unused -> new ArrayList<>()).add(selected);
    }

    BoolExpr headendActive(EncoderSlice slice, String router) {
      return or(slice, _headendActive.getOrDefault(router, List.of()));
    }

    BoolExpr headendForwarding(EncoderSlice slice, String router, GraphEdge edge) {
      return or(
          slice, _headendForwarding.getOrDefault(router, Map.of()).getOrDefault(edge, List.of()));
    }

    BoolExpr transitForwarding(EncoderSlice slice, String router, GraphEdge edge) {
      return or(
          slice, _transitForwarding.getOrDefault(router, Map.of()).getOrDefault(edge, List.of()));
    }

    BoolExpr active(EncoderSlice slice, String router) {
      return headendActive(slice, router);
    }

    BoolExpr forwarding(EncoderSlice slice, String router, GraphEdge edge) {
      return slice.mkOr(headendForwarding(slice, router, edge), transitForwarding(slice, router, edge));
    }
  }

  private static final class ResolvedSegment {
    private final SrSidBindingKey _key;

    private ResolvedSegment(SrSidBindingKey key) {
      _key = key;
    }
  }

  private SrPolicySmtEncoder() {}

  static void initConfigurationConstants(
      Context ctx,
      Solver solver,
      Map<String, Expr> allVariables,
      Map<String, Configuration> configurations) {
    for (Configuration configuration : configurations.values()) {
      SegmentRoutingConfig sr = configuration.getSegmentRoutingConfig();
      if (sr == null) {
        continue;
      }
      for (SegmentRoutingVrfConfig vrf : sr.getVrfs().values()) {
        for (SrPolicy policy : vrf.getPolicies()) {
          for (SrCandidatePath candidate : policy.getCandidates()) {
            String weightName = weightVariable(configuration.getHostname(), policy, candidate);
            ArithExpr weightVar = ctx.mkIntConst(weightName);
            allVariables.put(weightVar.toString(), weightVar);
            solver.add(ctx.mkEq(weightVar, ctx.mkInt(candidate.getWeight())));
            solver.add(ctx.mkGe(weightVar, ctx.mkInt(1)));
            solver.add(ctx.mkLe(weightVar, ctx.mkInt(SrCandidatePath.MAX_UNSIGNED_INT)));

            String prefName = preferenceVariable(configuration.getHostname(), policy, candidate);
            ArithExpr prefVar = ctx.mkIntConst(prefName);
            allVariables.put(prefVar.toString(), prefVar);
            solver.add(ctx.mkEq(prefVar, ctx.mkInt(candidate.getPreference())));
            solver.add(ctx.mkGe(prefVar, ctx.mkInt(0)));
            solver.add(ctx.mkLe(prefVar, ctx.mkInt(SrCandidatePath.MAX_UNSIGNED_INT)));
          }
        }
      }
    }
  }

  static SliceEncoding encode(EncoderSlice slice, IsisSpfSmtEncoder.SliceEncoding isis) {
    SliceEncoding result = new SliceEncoding();
    Map<Long, List<SrSidBinding>> labels = labelBindings(slice.getGraph().getConfigurations());
    for (Configuration configuration : slice.getGraph().getConfigurations().values()) {
      SegmentRoutingConfig sr = configuration.getSegmentRoutingConfig();
      if (sr == null) {
        continue;
      }
      for (SegmentRoutingVrfConfig vrf : sr.getVrfs().values()) {
        Map<String, SrSegmentList> lists = new HashMap<>();
        vrf.getSegmentLists().forEach(list -> lists.put(list.getKey().getName(), list));
        for (SrPolicy policy : vrf.getPolicies()) {
          encodePolicy(slice, isis, labels, configuration, policy, lists, result);
        }
      }
    }
    return result;
  }

  private static void encodePolicy(
      EncoderSlice slice,
      IsisSpfSmtEncoder.SliceEncoding isis,
      Map<Long, List<SrSidBinding>> labels,
      Configuration owner,
      SrPolicy policy,
      Map<String, SrSegmentList> lists,
      SliceEncoding result) {
    List<SrCandidatePath> candidates = new ArrayList<>(policy.getCandidates());
    candidates.sort(
        Comparator.comparingLong(SrCandidatePath::getPreference)
            .reversed()
            .thenComparing(SrCandidatePath::getName));
    Map<SrCandidatePath, BoolExpr> available = new LinkedHashMap<>();
    Map<SrCandidatePath, Map<String, Map<GraphEdge, List<BoolExpr>>>> forwarding =
        new LinkedHashMap<>();
    for (SrCandidatePath candidate : candidates) {
      Map<String, Map<GraphEdge, List<BoolExpr>>> candidateForwarding = new LinkedHashMap<>();
      forwarding.put(candidate, candidateForwarding);
      SrSegmentList list = lists.get(candidate.getSegmentList());
      BoolExpr expression =
          list == null
              ? slice.mkFalse()
              : segmentListAvailable(
                  slice,
                  isis,
                  labels,
                  owner.getHostname(),
                  policy,
                  candidate,
                  list,
                  candidateForwarding);
      String stem = candidateStem(owner.getHostname(), policy, candidate);
      BoolExpr variable = slice.getCtx().mkBoolConst(stem + "_available");
      register(slice, variable);
      slice.add(slice.mkEq(variable, slice.mkAnd(endpointMatches(slice, policy), expression)));
      available.put(candidate, variable);
    }

    String headend = owner.getHostname();
    Map<SrCandidatePath, BoolExpr> selectedByCandidate = new LinkedHashMap<>();
    List<ArithExpr> activeWeights = new ArrayList<>();
    for (SrCandidatePath candidate : candidates) {
      List<BoolExpr> higher = new ArrayList<>();
      ArithExpr candidatePreference = preference(slice, headend, policy, candidate);
      for (SrCandidatePath other : candidates) {
        if (other == candidate) {
          continue;
        }
        ArithExpr otherPreference = preference(slice, headend, policy, other);
        higher.add(
            slice.mkAnd(available.get(other), slice.mkGt(otherPreference, candidatePreference)));
      }
      BoolExpr selected =
          slice
              .getCtx()
              .mkBoolConst(candidateStem(headend, policy, candidate) + "_selected");
      register(slice, selected);
      slice.add(
          slice.mkEq(
              selected, slice.mkAnd(available.get(candidate), slice.mkNot(or(slice, higher)))));
      selectedByCandidate.put(candidate, selected);
      ArithExpr candidateWeight = weight(slice, headend, policy, candidate);
      activeWeights.add(
          (ArithExpr) slice.getCtx().mkITE(selected, candidateWeight, slice.mkInt(0)));

      Map<String, Map<GraphEdge, List<BoolExpr>>> candidateForwarding = forwarding.get(candidate);
      if (candidateForwarding.containsKey(headend)) {
        result.addHeadendActive(headend, selected);
      }
      candidateForwarding.forEach(
          (router, byEdge) ->
              byEdge.forEach(
                  (edge, expressions) ->
                      expressions.forEach(
                          expression -> {
                            BoolExpr guarded = slice.mkAnd(selected, expression);
                            if (router.equals(headend)) {
                              result.addHeadendForwarding(router, edge, guarded);
                            } else {
                              result.addTransitForwarding(router, edge, guarded);
                            }
                          })));
    }

    // Encode weighted multi-path traffic shares c_p = (selected_p * w_p) / Σ_q (selected_q * w_q).
    ArithExpr totalWeight =
        slice.getCtx().mkIntConst(policyStem(headend, policy) + "_total_weight");
    register(slice, totalWeight);
    ArithExpr weightSum =
        activeWeights.isEmpty()
            ? slice.mkInt(0)
            : activeWeights.size() == 1
                ? activeWeights.get(0)
                : slice.getCtx().mkAdd(activeWeights.toArray(new ArithExpr[0]));
    slice.add(slice.mkEq(totalWeight, weightSum));

    ArithExpr zeroReal = slice.getCtx().mkReal(0);
    for (SrCandidatePath candidate : candidates) {
      BoolExpr selected = selectedByCandidate.get(candidate);
      ArithExpr candidateWeight = weight(slice, headend, policy, candidate);
      ArithExpr share =
          slice.getCtx().mkRealConst(candidateStem(headend, policy, candidate) + "_share");
      register(slice, share);
      ArithExpr numerator =
          (ArithExpr)
              slice
                  .getCtx()
                  .mkITE(
                      selected,
                      slice.getCtx().mkInt2Real((com.microsoft.z3.IntExpr) candidateWeight),
                      zeroReal);
      ArithExpr denominator = slice.getCtx().mkInt2Real((com.microsoft.z3.IntExpr) totalWeight);
      ArithExpr ratio =
          (ArithExpr)
              slice
                  .getCtx()
                  .mkITE(
                      slice.mkEq(totalWeight, slice.mkInt(0)),
                      zeroReal,
                      slice.getCtx().mkDiv(numerator, denominator));
      slice.add(slice.mkEq(share, ratio));
    }
  }

  private static BoolExpr segmentListAvailable(
      EncoderSlice slice,
      IsisSpfSmtEncoder.SliceEncoding isis,
      Map<Long, List<SrSidBinding>> labels,
      String ingress,
      SrPolicy policy,
      SrCandidatePath candidate,
      SrSegmentList list,
      Map<String, Map<GraphEdge, List<BoolExpr>>> forwarding) {
    if (list.getSegments().isEmpty()) {
      return slice.mkFalse();
    }
    String current = ingress;
    List<BoolExpr> requirements = new ArrayList<>();
    int index = 0;
    for (SrSegment segment : list.getSegments()) {
      ResolvedSegment resolved = resolve(segment, labels, current);
      if (resolved == null) {
        return slice.mkFalse();
      }
      SrSidBindingKey key = resolved._key;
      String segmentStem = candidateStem(ingress, policy, candidate) + "_segment_" + index;
      switch (key.getType()) {
        case ADJACENCY:
          GraphEdge adjacency = outgoing(slice, key.getNode(), key.getInterfaceName());
          if (adjacency == null || adjacency.getPeer() == null || !current.equals(key.getNode())) {
            return slice.mkFalse();
          }
          BoolExpr adjacencyUp = IsisSpfSmtEncoder.edgeUp(slice, adjacency);
          requirements.add(adjacencyUp);
          emitForwarding(slice, segmentStem, Map.of(adjacency, adjacencyUp), forwarding);
          current = adjacency.getPeer();
          break;
        case NODE:
        case PREFIX:
          if (key.getPrefix() == null || key.getPrefix().getIpv4() == null) {
            return slice.mkFalse();
          }
          String targetNode = key.getNode();
          if (current.equals(targetNode)) {
            break;
          }
          Prefix prefix = key.getPrefix().getIpv4();
          BoolExpr routeAvailable = isis.routeAvailable(slice, current, prefix);
          requirements.add(routeAvailable);
          emitNodeSegmentForwarding(
              slice, isis, segmentStem, current, targetNode, prefix, routeAvailable, forwarding);
          current = targetNode;
          break;
        case BINDING:
        default:
          // Recursive binding-policy expansion is intentionally rejected until cycle detection and
          // preference inheritance are encoded.
          return slice.mkFalse();
      }
      index++;
    }
    return and(slice, requirements);
  }

  private static void emitNodeSegmentForwarding(
      EncoderSlice slice,
      IsisSpfSmtEncoder.SliceEncoding isis,
      String segmentStem,
      String startNode,
      String targetNode,
      Prefix prefix,
      BoolExpr routeAvailable,
      Map<String, Map<GraphEdge, List<BoolExpr>>> result) {
    List<String> routers = isis.routersForPrefix(prefix);
    if (!routers.contains(startNode)) {
      return;
    }
    Map<String, BoolExpr> onPath = new LinkedHashMap<>();
    for (String router : routers) {
      if (router.equals(startNode)) {
        onPath.put(router, routeAvailable);
      } else {
        BoolExpr var = slice.getCtx().mkBoolConst(segmentStem + "_on_path_" + sanitize(router));
        register(slice, var);
        onPath.put(router, var);
      }
    }
    Map<String, List<BoolExpr>> incoming = new LinkedHashMap<>();
    for (String router : routers) {
      if (router.equals(targetNode)) {
        continue;
      }
      Map<GraphEdge, BoolExpr> nextHops = isis.nextHopsToPrefix(slice, router, prefix);
      BoolExpr routerOnPath = onPath.get(router);
      for (Map.Entry<GraphEdge, BoolExpr> entry : nextHops.entrySet()) {
        GraphEdge edge = entry.getKey();
        BoolExpr variable =
            slice
                .getCtx()
                .mkBoolConst(
                    segmentStem
                        + "_forward_"
                        + sanitize(edge.getRouter())
                        + "_"
                        + sanitize(edge.getStart().getName()));
        register(slice, variable);
        slice.add(slice.mkEq(variable, slice.mkAnd(routerOnPath, entry.getValue())));
        result
            .computeIfAbsent(edge.getRouter(), unused -> new LinkedHashMap<>())
            .computeIfAbsent(edge, unused -> new ArrayList<>())
            .add(variable);
        if (edge.getPeer() != null && onPath.containsKey(edge.getPeer())) {
          incoming.computeIfAbsent(edge.getPeer(), unused -> new ArrayList<>()).add(variable);
        }
      }
    }
    for (String router : routers) {
      if (router.equals(startNode)) {
        continue;
      }
      slice.add(slice.mkEq(onPath.get(router), or(slice, incoming.getOrDefault(router, List.of()))));
    }
  }

  private static void emitForwarding(
      EncoderSlice slice,
      String stem,
      Map<GraphEdge, BoolExpr> forwarding,
      Map<String, Map<GraphEdge, List<BoolExpr>>> result) {
    for (Map.Entry<GraphEdge, BoolExpr> entry : forwarding.entrySet()) {
      BoolExpr variable =
          slice
              .getCtx()
              .mkBoolConst(
                  stem
                      + "_forward_"
                      + sanitize(entry.getKey().getRouter())
                      + "_"
                      + sanitize(entry.getKey().getStart().getName()));
      register(slice, variable);
      slice.add(slice.mkEq(variable, entry.getValue()));
      result
          .computeIfAbsent(entry.getKey().getRouter(), unused -> new LinkedHashMap<>())
          .computeIfAbsent(entry.getKey(), unused -> new ArrayList<>())
          .add(variable);
    }
  }

  @Nullable
  private static ResolvedSegment resolve(
      SrSegment segment, Map<Long, List<SrSidBinding>> labels, String currentNode) {
    if (segment.getBindingKey() != null) {
      return new ResolvedSegment(segment.getBindingKey());
    }
    SrSidValue sid = segment.getSid();
    if (sid == null || sid.getType() != SrSidValue.Type.MPLS_LABEL) {
      return null;
    }
    List<SrSidBinding> bindings = labels.get(sid.getMplsLabel());
    if (bindings == null) {
      return null;
    }
    // Adjacency SIDs have local significance. Prefer the binding owned by the router currently
    // processing the label. Only globally significant node/prefix bindings are usable remotely.
    List<SrSidBinding> local = new ArrayList<>();
    List<SrSidBinding> global = new ArrayList<>();
    for (SrSidBinding binding : bindings) {
      if (binding.getKey().getNode().equals(currentNode)) {
        local.add(binding);
      }
      SrSidBindingKey.Type type = binding.getKey().getType();
      if (type == SrSidBindingKey.Type.NODE || type == SrSidBindingKey.Type.PREFIX) {
        global.add(binding);
      }
    }
    List<SrSidBinding> candidates = local.isEmpty() ? global : local;
    return candidates.size() == 1 ? new ResolvedSegment(candidates.get(0).getKey()) : null;
  }

  private static Map<Long, List<SrSidBinding>> labelBindings(
      Map<String, Configuration> configurations) {
    Map<Long, List<SrSidBinding>> result = new LinkedHashMap<>();
    for (Configuration configuration : configurations.values()) {
      SegmentRoutingConfig sr = configuration.getSegmentRoutingConfig();
      if (sr == null) {
        continue;
      }
      for (SegmentRoutingVrfConfig vrf : sr.getVrfs().values()) {
        for (SrSidBinding binding : vrf.getSidBindings()) {
          if (binding.getSid().getType() == SrSidValue.Type.MPLS_LABEL) {
            result
                .computeIfAbsent(binding.getSid().getMplsLabel(), unused -> new ArrayList<>())
                .add(binding);
          }
        }
      }
    }
    return result;
  }

  private static BoolExpr endpointMatches(EncoderSlice slice, SrPolicy policy) {
    SrPolicyEndpoint endpoint = policy.getKey().getEndpoint();
    if (endpoint.getFamily() != SrPolicyEndpoint.Family.IPV4 || endpoint.getIpv4() == null) {
      return slice.mkFalse();
    }
    return slice.isRelevantFor(
        Prefix.create(endpoint.getIpv4(), Prefix.MAX_PREFIX_LENGTH),
        slice.getSymbolicPacket().getDstIp());
  }

  @Nullable
  private static GraphEdge outgoing(EncoderSlice slice, String router, String iface) {
    for (GraphEdge edge : slice.getGraph().getEdgeMap().getOrDefault(router, List.of())) {
      if (edge.getStart().getName().equals(iface)) {
        return edge;
      }
    }
    return null;
  }

  static String weightVariable(String hostname, SrPolicy policy, SrCandidatePath candidate) {
    return "Config_"
        + sanitize(hostname)
        + "_SrPolicy_"
        + sanitize(policy.getName())
        + "_Path_"
        + sanitize(candidate.getName())
        + "_weight";
  }

  static String preferenceVariable(String hostname, SrPolicy policy, SrCandidatePath candidate) {
    return "Config_"
        + sanitize(hostname)
        + "_SrPolicy_"
        + sanitize(policy.getName())
        + "_Path_"
        + sanitize(candidate.getName())
        + "_preference";
  }

  private static ArithExpr weight(
      EncoderSlice slice, String hostname, SrPolicy policy, SrCandidatePath candidate) {
    String name = weightVariable(hostname, policy, candidate);
    Expr value = slice.getAllVariables().get(name);
    if (value instanceof ArithExpr) {
      return (ArithExpr) value;
    }
    return slice.getCtx().mkInt(candidate.getWeight());
  }

  private static ArithExpr preference(
      EncoderSlice slice, String hostname, SrPolicy policy, SrCandidatePath candidate) {
    String name = preferenceVariable(hostname, policy, candidate);
    Expr value = slice.getAllVariables().get(name);
    if (value instanceof ArithExpr) {
      return (ArithExpr) value;
    }
    return slice.getCtx().mkInt(candidate.getPreference());
  }

  private static String policyStem(String hostname, SrPolicy policy) {
    return "SR-POLICY_" + sanitize(hostname) + "_" + sanitize(policy.getName());
  }

  private static String candidateStem(String hostname, SrPolicy policy, SrCandidatePath candidate) {
    return policyStem(hostname, policy) + "_" + sanitize(candidate.getName());
  }

  private static BoolExpr or(EncoderSlice slice, List<BoolExpr> expressions) {
    return expressions.isEmpty()
        ? slice.mkFalse()
        : slice.mkOr(expressions.toArray(new BoolExpr[0]));
  }

  private static BoolExpr and(EncoderSlice slice, List<BoolExpr> expressions) {
    return expressions.isEmpty()
        ? slice.mkTrue()
        : slice.mkAnd(expressions.toArray(new BoolExpr[0]));
  }

  private static void register(EncoderSlice slice, Expr expression) {
    slice.getAllVariables().put(expression.toString(), expression);
  }

  private static String sanitize(String raw) {
    return raw.replaceAll("[^A-Za-z0-9_]", "_");
  }
}
