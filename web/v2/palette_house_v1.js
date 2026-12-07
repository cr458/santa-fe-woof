/* Santa Fe forecast: every data colour scale, in one file.
   Swap a scheme by editing this object; the maps, keys and charts on every page read from it.
   Format (per field):
     bounds  ascending class edges; class i covers [bounds[i], bounds[i+1]), the last class is [last bound, +inf)
     colors  one colour per class, same length as bounds
     under   optional colour for values below bounds[0]; without it those values get no fill
     emphasis optional {value, label}: an isoline the maps draw heavier (32 °F)
   Placeholder: the house scales (blue snow and water, diverging at 32 °F, viridis wind, diverging at 0 for
   differences), lightest classes kept strong enough to read on terrain. */
var SF_PALETTE = (function () {
  var temp = {
    bounds: [-16, -12, -8, -4, 0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64],
    under: '#0f2547',
    colors: ['#14325b', '#1a3f70', '#204b83', '#275893', '#2f65a3', '#3b74af', '#4883bc', '#5c93c7', '#71a4d0', '#87b4d9', '#9ec2e1', '#b4d0e8',
             '#f4c09a', '#efa87b', '#e7915e', '#dd7946', '#cd6335', '#ba4d26', '#a13b1d', '#862d15', '#6a210e'],
    emphasis: { value: 32, label: '32 °F' },
  };
  var viridisR = ['#fde725', '#b5de2b', '#6ece58', '#35b779', '#1f9e89', '#26828e', '#31688e', '#3e4989', '#482878', '#440154'];
  var diverging = ['#1d4e89', '#5f97c9', '#a9c9e6', '#e9e4da', '#f2b98f', '#e08a5a', '#b34a20'];
  return {
    id: 'house-v1',
    name: 'House scales (placeholder)',
    t2: temp,
    wchill: temp,
    snow: {
      bounds: [0.1, 1, 2, 3, 4, 6, 8, 12, 18, 24],
      colors: ['#aecde8', '#8fbadf', '#6fa5d3', '#4f8fc6', '#3a7ab5', '#2864a2', '#1c4f8c', '#143e75', '#0d2e5f', '#08214a'],
    },
    precip: {
      bounds: [0.01, 0.1, 0.25, 0.5, 1, 1.5, 2, 3],
      colors: ['#a6d7da', '#77c0c9', '#4ea5b8', '#318aa5', '#206f91', '#16577a', '#0f4161', '#0a2d47'],
    },
    wspd: { bounds: [0, 5, 10, 15, 20, 25, 30, 40, 50, 60], colors: viridisR },
    gust: { bounds: [0, 5, 10, 15, 20, 25, 30, 40, 50, 60], colors: viridisR },
    snowlvl: { bounds: [6000, 6500, 7000, 7500, 8000, 8500, 9000, 9500], under: '#fde725',
               colors: ['#b5de2b', '#6ece58', '#35b779', '#1f9e89', '#26828e', '#31688e', '#3e4989', '#482878'] },
    rh: { bounds: [20, 30, 40, 50, 60, 70, 80, 90], under: '#fde725',
          colors: ['#b5de2b', '#6ece58', '#35b779', '#1f9e89', '#26828e', '#31688e', '#3e4989', '#482878'] },
    dt2: { bounds: [-4, -2, -1, 1, 2, 4], under: diverging[0], colors: diverging.slice(1), emphasis: { value: 0, label: 'no difference' } },
    dsnow: { bounds: [-3, -1, -0.25, 0.25, 1, 3], under: diverging[0], colors: diverging.slice(1), emphasis: { value: 0, label: 'no difference' } },
    chart: { snowBars: '#4f8fc6' },
  };
})();
